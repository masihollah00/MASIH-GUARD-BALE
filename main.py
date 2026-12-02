"""MASIH GUARD BALE — independent Bale bot polling entry point."""
import logging,time
from bale_api import BaleClient
from calendar_service import format_today,observance_image_url
from config import TOKEN,OWNER_ID,POLL_TIMEOUT,TIMEZONE
from database import init_db,upsert_user,start_trial_once,access_status,grant_access,log_action,connect
logging.basicConfig(level=logging.INFO,format='%(asctime)s | %(levelname)s | %(message)s')
log=logging.getLogger('masih-guard-bale')
BRAND='『 Masih Hackring 』'
HELP=('🛡 <b>MASIH GUARD BALE</b>\n'+BRAND+'\n\n'
      '/calendar — تقویم و مناسبت‌های امروز\n/help — راهنما\n/status — وضعیت اشتراک\n/panel — پنل مالک')
def send_calendar(bot,chat_id):
    caption=format_today()
    try: bot.send_photo(chat_id,observance_image_url(),caption=caption,parse_mode='HTML')
    except Exception as exc:
        log.warning('Calendar image could not be sent: %s',exc)
        bot.send_message(chat_id,caption,parse_mode='HTML')
def handle_message(bot,message):
    chat=message.get('chat') or {}; sender=message.get('from') or {}
    chat_id=chat.get('id'); uid=sender.get('id')
    if chat_id is None or uid is None: return
    text=(message.get('text') or '').strip()
    upsert_user(uid,sender.get('username',''),sender.get('first_name',''))
    if text.startswith('/start'):
        active,until=access_status(uid)
        if not active: active,until=start_trial_once(uid)
        if not active:
            bot.send_message(chat_id,'⛔ دوره رایگان ۳۰روزه شما قبلاً استفاده شده یا پایان یافته است. برای تمدید با مالک ربات تماس بگیرید.')
            return
        bot.send_message(chat_id,f'سلام! به <b>MASIH GUARD BALE</b> خوش آمدی.\nاعتبار تا: <b>{until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}</b>\n\n{HELP}',parse_mode='HTML')
        log_action(uid,'start','trial/access checked'); return
    if text.startswith('/help'):
        bot.send_message(chat_id,HELP,parse_mode='HTML'); return
    if text.startswith('/status'):
        active,until=access_status(uid)
        if not active and not until:
            bot.send_message(chat_id,'دوره آزمایشی شما هنوز شروع نشده است. /start را بزنید.'); return
        end=until.astimezone(TIMEZONE).strftime('%Y/%m/%d %H:%M') if until else 'ندارد'
        bot.send_message(chat_id,f'وضعیت: {"فعال" if active else "منقضی"}\nاعتبار تا: {end}'); return
    if text.startswith('/panel'):
        if not OWNER_ID or int(uid)!=OWNER_ID:
            bot.send_message(chat_id,'این بخش مخصوص مالک ربات است.'); return
        bot.send_message(chat_id,'👑 پنل مالک\n/owner_stats — آمار کاربران\n/grant USER_ID DAYS — تمدید دسترسی'); return
    if text.startswith('/owner_stats') and OWNER_ID and int(uid)==OWNER_ID:
        with connect() as db: count=db.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        bot.send_message(chat_id,f'تعداد کاربران ثبت‌شده: {count}'); return
    if text.startswith('/grant ') and OWNER_ID and int(uid)==OWNER_ID:
        parts=text.split()
        if len(parts)==3 and parts[1].isdigit() and parts[2].isdigit():
            until=grant_access(parts[1],int(parts[2])); log_action(uid,'grant_access',f'{parts[1]} +{parts[2]} days')
            bot.send_message(chat_id,f'دسترسی تمدید شد تا {until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}')
        else: bot.send_message(chat_id,'فرمت صحیح: /grant USER_ID DAYS')
        return
    active,_=access_status(uid)
    if not active:
        bot.send_message(chat_id,'⛔ برای استفاده از امکانات، ابتدا /start را بزنید یا اشتراک را تمدید کنید.'); return
    if text.startswith('/calendar') or text.startswith('/date'):
        send_calendar(bot,chat_id); return
    if text.startswith('/ping'):
        bot.send_message(chat_id,'🟢 ربات فعال است.'); return
    if text.startswith('/'):
        bot.send_message(chat_id,'این فرمان هنوز در نسخه پایه فعال نشده است. /help')
def main():
    if not TOKEN: raise SystemExit('خطا: متغیر محیطی BALE_BOT_TOKEN تنظیم نشده است؛ توکن را در کد یا GitHub قرار ندهید.')
    init_db(); bot=BaleClient(); offset=None
    log.info('MASIH GUARD BALE polling started')
    while True:
        try:
            updates=bot.get_updates(offset=offset,timeout=POLL_TIMEOUT)
            for update in updates:
                offset=int(update.get('update_id',0))+1
                message=update.get('message') or update.get('edited_message')
                if message:
                    try: handle_message(bot,message)
                    except Exception: log.exception('Message handler failed')
        except KeyboardInterrupt: break
        except Exception as exc:
            log.exception('Polling error: %s',exc); time.sleep(4)
if __name__=='__main__': main()
