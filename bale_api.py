"""HTTP client for Bale Bot API. Methods are deliberately kept explicit."""
import requests
from config import TOKEN, API_BASE
class BaleAPIError(RuntimeError): pass
class BaleClient:
    def __init__(self, token=None):
        self.token=token or TOKEN
        if not self.token: raise BaleAPIError('BALE_BOT_TOKEN تنظیم نشده است')
        self.session=requests.Session()
        self.session.headers.update({'User-Agent':'MASIH-GUARD-BALE/1.0'})
    def call(self, method, **payload):
        response=self.session.post(API_BASE.format(token=self.token,method=method),json=payload,timeout=40)
        response.raise_for_status()
        data=response.json()
        if not data.get('ok',data.get('success',False)): raise BaleAPIError(str(data.get('description') or data))
        return data.get('result',data.get('data'))
    def get_updates(self,offset=None,timeout=25):
        payload={'timeout':timeout,'allowed_updates':['message','callback_query']}
        if offset is not None: payload['offset']=offset
        return self.call('getUpdates',**payload) or []
    def send_message(self,chat_id,text,**kwargs): return self.call('sendMessage',chat_id=chat_id,text=text,**kwargs)
    def send_photo(self,chat_id,photo,caption='',**kwargs): return self.call('sendPhoto',chat_id=chat_id,photo=photo,caption=caption,**kwargs)
    def answer_callback(self,callback_query_id,text='',**kwargs): return self.call('answerCallbackQuery',callback_query_id=callback_query_id,text=text,**kwargs)
