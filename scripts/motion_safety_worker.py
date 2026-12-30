#!/usr/bin/env python3
import signal,time
from app import create_app,db
from app.mobile_safety import reevaluate_pending_safety_events,send_due_notifications
from app.gap_closure import dispatch_alarm_emails,send_due_weekly_reports,sweep_flat_signal
from app.push_service import dispatch_pushes
running=True
last={'alarm_mail':0.0,'weekly':0.0,'flat':0.0,'push':0.0}
EVERY={'alarm_mail':60.0,'weekly':600.0,'flat':900.0,'push':30.0}
def stop(*_):
 global running;running=False
def due(name):
 if time.time()-last[name]>=EVERY[name]:
  last[name]=time.time();return True
 return False
def guarded(app,label,fn):
 try:fn()
 except Exception:
  db.session.rollback();app.logger.exception('%s failed safely',label)
def run_once(app):
 with app.app_context():
  try:
   processed=reevaluate_pending_safety_events();send_due_notifications()
   if processed:app.logger.info('Motion Safety reevaluated %s pending event(s)',processed)
  except Exception:
   db.session.rollback();app.logger.exception('Motion Safety worker cycle failed safely');processed=0
  if due('alarm_mail'):guarded(app,'Alarm e-mail dispatch',dispatch_alarm_emails)
  if due('weekly'):guarded(app,'Weekly fleet report',send_due_weekly_reports)
  if due('push'):guarded(app,'Web push dispatch',dispatch_pushes)
  if due('flat'):guarded(app,'Livestock flat-signal sweep',sweep_flat_signal)
  return processed
def main():
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop);app=create_app()
 while running:run_once(app);time.sleep(10)
if __name__=='__main__':main()
