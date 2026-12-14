"""HTTP client for Bale Bot API, including multipart photo uploads."""
from pathlib import Path
import mimetypes
import requests
from config import TOKEN, API_BASE


class BaleAPIError(RuntimeError):
    pass


class BaleClient:
    def __init__(self, token=None):
        self.token = token or TOKEN
        if not self.token:
            raise BaleAPIError("BALE_BOT_TOKEN تنظیم نشده است")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "MASIH-GUARD-BALE/1.1"})

    def call(self, method, **payload):
        try:
            response = self.session.post(
                API_BASE.format(token=self.token, method=method),
                json=payload,
                timeout=65 if method == "getUpdates" else 40,
            )
            try:
                data = response.json()
            except ValueError:
                if not response.ok:
                    raise BaleAPIError(f"{method} HTTP {response.status_code}; response was not valid JSON")
                raise BaleAPIError(f"{method} returned invalid JSON")
            if not isinstance(data, dict):
                if not response.ok:
                    raise BaleAPIError(f"{method} HTTP {response.status_code}; response format was unexpected")
                raise BaleAPIError(f"{method} returned an unexpected response")
            if not response.ok or not data.get("ok", data.get("success", False)):
                description = data.get("description") or data.get("message") or f"HTTP {response.status_code}"
                raise BaleAPIError(f"{method}: {description}")
        except requests.RequestException as exc:
            # Do not expose the token-bearing API URL in server logs.
            raise BaleAPIError(
                f"{method} network request failed ({type(exc).__name__})"
            ) from None
        return data.get("result", data.get("data"))

    def close(self):
        """Close the reusable HTTP session during graceful service shutdown."""
        self.session.close()

    def get_updates(self, offset=None, timeout=25):
        payload = {"timeout": timeout, "allowed_updates": ["message", "edited_message", "callback_query", "channel_post", "edited_channel_post"]}
        if offset is not None:
            payload["offset"] = offset
        return self.call("getUpdates", **payload) or []

    def send_message(self, chat_id, text, **kwargs):
        return self.call("sendMessage", chat_id=chat_id, text=text, **kwargs)

    def edit_message_text(self, chat_id, message_id, text, **kwargs):
        return self.call(
            "editMessageText",
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            **kwargs,
        )

    def send_photo(self, chat_id, photo, caption="", **kwargs):
        # Bale accepts a remote URL/file_id or a multipart uploaded image.
        if isinstance(photo, (str, Path)) and Path(str(photo)).is_file():
            url = API_BASE.format(token=self.token, method="sendPhoto")
            with open(photo, "rb") as image_file:
                data = {"chat_id": str(chat_id), "caption": caption}
                data.update({key: str(value) for key, value in kwargs.items() if value is not None})
                response = self.session.post(
                    url,
                    data=data,
                    files={"photo": (Path(photo).name, image_file, mimetypes.guess_type(str(photo))[0] or "application/octet-stream")},
                    timeout=60,
                )
            try:
                response.raise_for_status()
                result = response.json()
            except requests.RequestException as exc:
                raise BaleAPIError(
                    f"sendPhoto network/HTTP request failed ({type(exc).__name__})"
                ) from None
            except ValueError:
                raise BaleAPIError("sendPhoto returned invalid JSON") from None
            if not isinstance(result, dict):
                raise BaleAPIError("sendPhoto returned an unexpected response")
            if not result.get("ok", result.get("success", False)):
                raise BaleAPIError(str(result.get("description") or result))
            return result.get("result", result.get("data"))
        return self.call("sendPhoto", chat_id=chat_id, photo=photo, caption=caption, **kwargs)

    def get_chat(self, chat_id):
        return self.call("getChat", chat_id=chat_id)

    def get_chat_member_count(self, chat_id):
        """Return the current member count for one specific group."""
        return self.call("getChatMembersCount", chat_id=chat_id)

    def get_file(self, file_id):
        return self.call("getFile", file_id=file_id)

    def download_file(self, file_id, max_bytes=20 * 1024 * 1024):
        info = self.get_file(file_id)
        path = (info or {}).get("file_path")
        size = int((info or {}).get("file_size") or 0)
        if not path:
            raise BaleAPIError("Bale did not return a file_path")
        if size and size > max_bytes:
            raise BaleAPIError("File exceeds the configured download limit")
        url = f"https://tapi.bale.ai/file/bot{self.token}/{path}"
        response = self.session.get(url, timeout=60, stream=True)
        response.raise_for_status()
        chunks = []
        total = 0
        for chunk in response.iter_content(64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise BaleAPIError("Downloaded file exceeds the configured limit")
            chunks.append(chunk)
        return b"".join(chunks), info

    def send_document(self, chat_id, document, caption="", **kwargs):
        """Upload a local document through Bale multipart transport."""
        if isinstance(document, (str, Path)) and Path(str(document)).is_file():
            path = Path(document)
            url = API_BASE.format(token=self.token, method="sendDocument")
            with open(path, "rb") as source:
                data = {"chat_id": str(chat_id), "caption": caption}
                data.update({key: str(value) for key, value in kwargs.items() if value is not None})
                response = self.session.post(
                    url,
                    data=data,
                    files={"document": (path.name, source, mimetypes.guess_type(str(path))[0] or "application/octet-stream")},
                    timeout=90,
                )
            try:
                response.raise_for_status()
                result = response.json()
            except requests.RequestException as exc:
                raise BaleAPIError(f"sendDocument network/HTTP request failed ({type(exc).__name__})") from None
            except ValueError:
                raise BaleAPIError("sendDocument returned invalid JSON") from None
            if not isinstance(result, dict) or not result.get("ok", result.get("success", False)):
                raise BaleAPIError(str((result or {}).get("description") or "sendDocument failed"))
            return result.get("result", result.get("data"))
        return self.call("sendDocument", chat_id=chat_id, document=document, caption=caption, **kwargs)

    def get_me(self):
        return self.call("getMe")

    def send_audio(self, chat_id, audio, caption="", **kwargs):
        return self.call("sendAudio", chat_id=chat_id, audio=audio, caption=caption, **kwargs)

    def send_video(self, chat_id, video, caption="", **kwargs):
        return self.call("sendVideo", chat_id=chat_id, video=video, caption=caption, **kwargs)

    def pin_chat_message(self, chat_id, message_id, **kwargs):
        return self.call("pinChatMessage", chat_id=chat_id, message_id=message_id, **kwargs)

    def unpin_chat_message(self, chat_id, message_id=None):
        payload = {"chat_id": chat_id}
        if message_id is not None:
            payload["message_id"] = message_id
        return self.call("unpinChatMessage", **payload)

    def set_chat_title(self, chat_id, title):
        return self.call("setChatTitle", chat_id=chat_id, title=title)

    def get_chat_member(self, chat_id, user_id):
        return self.call("getChatMember", chat_id=chat_id, user_id=user_id)

    def set_chat_permissions(self, chat_id, permissions):
        return self.call("setChatPermissions", chat_id=chat_id, permissions=permissions)

    def restrict_chat_member(self, chat_id, user_id, permissions, **kwargs):
        payload = {"chat_id": chat_id, "user_id": user_id, "permissions": permissions}
        payload.update(kwargs)
        try:
            return self.call("restrictChatMember", **payload)
        except Exception:
            # Compatibility fallback preserves the requested expiry timestamp.
            flat_payload = {"chat_id": chat_id, "user_id": user_id}
            flat_payload.update(permissions)
            flat_payload.update(kwargs)
            return self.call("restrictChatMember", **flat_payload)

    def ban_chat_member(self, chat_id, user_id, **kwargs):
        return self.call("banChatMember", chat_id=chat_id, user_id=user_id, **kwargs)

    def unban_chat_member(self, chat_id, user_id, **kwargs):
        return self.call("unbanChatMember", chat_id=chat_id, user_id=user_id, **kwargs)

    def create_chat_invite_link(self, chat_id, **kwargs):
        return self.call("createChatInviteLink", chat_id=chat_id, **kwargs)

    def export_chat_invite_link(self, chat_id):
        return self.call("exportChatInviteLink", chat_id=chat_id)

    def delete_message(self, chat_id, message_id):
        return self.call("deleteMessage", chat_id=chat_id, message_id=message_id)

    def answer_callback(self, callback_query_id, text="", **kwargs):
        return self.call("answerCallbackQuery", callback_query_id=callback_query_id, text=text, **kwargs)
