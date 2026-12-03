"""Optional multimodal moderation for user-posted images and short videos."""
import base64
import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from config import AI_API_KEY, AI_BASE_URL, AI_MODEL

log=logging.getLogger("masih-vision")
MAX_MEDIA_BYTES=18*1024*1024
_RESULT_CACHE={}

def _classify(images):
    import requests
    if not AI_API_KEY or not images:
        return None
    content=[{"type":"text","text":(
        "Review these user-submitted group media frames for explicit adult sexual content or visible nudity. "
        "Do not flag ordinary people, normal clothing, swimwear by itself, medical/educational context, "
        "or non-sexual art. Return ONLY JSON: "
        '{"unsafe":true|false,"category":"explicit_sexual_content|nudity|none","confidence":0.0}. '
        "Set unsafe=true only for clear explicit sexual content or clear nudity."
    )}]
    for raw,mime in images[:4]:
        encoded=base64.b64encode(raw).decode("ascii")
        content.append({"type":"image_url","image_url":{"url":f"data:{mime};base64,{encoded}"}})
    try:
        response=requests.post(
            f"{AI_BASE_URL}/chat/completions",
            headers={"Authorization":f"Bearer {AI_API_KEY}","Content-Type":"application/json",
                     "HTTP-Referer":"https://github.com/masihollah00/MASIH-GUARD-BALE",
                     "X-Title":"MASIH GUARD Media Moderation"},
            json={"model":AI_MODEL,"messages":[{"role":"user","content":content}],
                  "temperature":0,"max_tokens":120},
            timeout=30,
        )
        response.raise_for_status()
        answer=response.json()["choices"][0]["message"]["content"].strip()
        start=answer.find("{");end=answer.rfind("}")
        if start<0 or end<=start:raise ValueError("Vision model did not return JSON")
        result=json.loads(answer[start:end+1])
        if result.get("unsafe") is True and float(result.get("confidence",0))>=0.72:
            return {"unsafe":True,"category":str(result.get("category") or "explicit_content")}
        return {"unsafe":False,"category":"none"}
    except Exception:
        log.exception("Vision moderation request failed")
        return None

def _video_frames(raw,duration=0):
    ffmpeg=shutil.which("ffmpeg")
    if not ffmpeg:
        try:
            import imageio_ffmpeg
            ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            return None
    with tempfile.TemporaryDirectory(prefix="mg-vision-") as tmp:
        source=Path(tmp)/"source.mp4";source.write_bytes(raw)
        frames=[]
        # Sample four moments across the clip. This is screening, not frame-by-frame review.
        duration=max(0.0,float(duration or 0))
        moments=(0, duration*0.25, duration*0.5, duration*0.75) if duration else (0,3,8,15)
        for index,second in enumerate(moments):
            target=Path(tmp)/f"frame-{index}.jpg"
            try:
                subprocess.run([ffmpeg,"-loglevel","error","-ss",str(second),"-i",str(source),
                                "-frames:v","1","-vf","scale=640:-2",str(target)],
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=12,check=True)
                if target.exists() and target.stat().st_size:
                    frames.append((target.read_bytes(),"image/jpeg"))
            except Exception:
                continue
        return frames or None

def inspect_message(bot,message):
    """Return True only when unsafe media is confidently detected; None means unavailable."""
    photo=message.get("photo") or []
    video=message.get("video") or message.get("animation") or None
    file_id=None;is_video=False
    if photo and isinstance(photo,list):
        largest=max((p for p in photo if isinstance(p,dict)),key=lambda p:int(p.get("file_size") or 0),default={})
        file_id=largest.get("file_id")
    elif isinstance(video,dict):
        file_id=video.get("file_id");is_video=True
    if not file_id:return False
    cached=_RESULT_CACHE.get(str(file_id))
    if cached and __import__("time").monotonic()-cached[0]<300:
        return cached[1]
    if not AI_API_KEY:
        return None
    try:
        raw,info=bot.download_file(file_id,max_bytes=MAX_MEDIA_BYTES)
        if is_video:
            frames=_video_frames(raw,(video or {}).get("duration",0))
            if frames is None:return None
        else:
            frames=[(raw,"image/jpeg")]
        result=_classify(frames)
        if result is None:return None
        unsafe=bool(result.get("unsafe"))
        _RESULT_CACHE[str(file_id)]=(__import__("time").monotonic(),unsafe)
        if len(_RESULT_CACHE)>2000:
            _RESULT_CACHE.clear()
        return unsafe
    except Exception:
        log.exception("Could not inspect Bale media file")
        return None
