"""Five-day RF business calendar, receipt is day one. Never reset by reminder."""
from datetime import date, datetime, timedelta
import re

CALENDARS={
 2025:{'off':{'05-02','05-08','06-13','11-03','12-31'},'on':{'11-01'}},
 2026:{'off':{'01-09','12-31'},'on':set()},
 2027:{'off':{'02-22','05-03','05-10','06-14','11-05','12-31'},'on':{'02-20'}},
}
SOURCES={2025:'https://publication.pravo.gov.ru/document/0001202410040023',2026:'https://static.government.ru/media/files/4jeB8hNKm69ggOa9yDiYOli6YoAyM21i.pdf',2027:'https://government.ru/docs/all/166346/'}
HOLIDAYS={(1,d) for d in range(1,9)}|{(2,23),(3,8),(5,1),(5,9),(6,12),(11,4)}

def workday(d):
    if d.year not in CALENDARS:raise ValueError('Нет проверенного календаря на '+str(d.year))
    c=CALENDARS[d.year];key=d.strftime('%m-%d')
    if key in c['on']:return True
    if key in c['off'] or (d.month,d.day) in HOLIDAYS:return False
    # Holiday weekends transfer to Monday except Jan 1–8 (government transfers).
    for delta in (1,2):
        prior=d-timedelta(days=delta)
        if d.weekday()==0 and prior.weekday()>=5 and (prior.month,prior.day) in HOLIDAYS and prior.month!=1:return False
    return d.weekday()<5

def review_due(received,days=5):
    if not isinstance(days,int) or isinstance(days,bool) or days<1:raise ValueError('Число рабочих дней должно быть положительным')
    d=date.fromisoformat(received[:10]);count=0
    while count<days:
        if workday(d):count+=1
        if count<days:d+=timedelta(days=1)
    return d.isoformat()

def is_rd_review(record):
    if record.get('direction')!='Входящее':return False
    from mail_context import rd_request
    return rd_request(record)

def status(due,state,today=None):
    if state=='Завершено':return 'Завершено'
    if not due:return 'Срок не задан'
    today=today or date.today();d=date.fromisoformat(due)
    if d<today:return 'Просрочено'
    if d==today:return 'Сегодня'
    try:n=sum(workday(today+timedelta(days=i)) for i in range(1,(d-today).days+1))
    except ValueError:return 'До '+d.strftime('%d.%m.%Y')
    return f'Осталось {n} раб. дн.'
