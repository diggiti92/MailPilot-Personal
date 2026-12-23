"""Fetch a verified original only for the active action, never into SQLite."""
def original_text(raw):
    from email import policy
    from email.parser import BytesParser
    from core import HtmlText,clean
    message=BytesParser(policy=policy.default).parsebytes(raw)
    part=message.get_body(preferencelist=('plain','html'))
    if part is None:return ''
    try:body=part.get_content()
    except (LookupError,UnicodeError):body=(part.get_payload(decode=True) or b'').decode('utf-8','replace')
    if part.get_content_type()=='text/html':
        parser=HtmlText();parser.feed(body);body=''.join(parser.result)
    return clean(body)

def original_from_server(store,box,identity,folder=None,checkpoint=lambda:None):
    locations=[loc for loc in store.locations(identity) if loc[0].casefold()==box.account.casefold()]
    locations.sort(key=lambda loc:loc[1]!=folder)
    if not locations:raise RuntimeError('Нет адреса оригинала на сервере. Обновите почту. Локально импортированные письма сохраняются отдельно.')
    errors=[]
    for location in locations:
        checkpoint()
        try:return box.verify(location,identity)
        except Exception as error:errors.append(str(error))
    raise RuntimeError('Оригинал недоступен на сервере. Обновите список папок. '+errors[-1])

def request_original(app,record,callback=None,force=False):
    if app.store.has_original(record['id']):return True
    if app.worker:return False
    key=(record['id'],app.settings.get('account'),app.selected_folder)
    attempted=getattr(app,'_online_attempted',set())
    if not force and key in attempted:return False
    if not app.settings.get('account') or not app.password.text():return False
    attempted.add(key);app._online_attempted=attempted
    app.store.clear_originals()
    from mailbox import Mailbox
    from connection_ui import connect_mail
    account=app.settings['account'];password=app.password.text();folder=app.selected_folder
    def work(worker):
        worker.progress.emit('Загружаю оригинал с сервера для просмотра без сохранения на диск')
        box=connect_mail(Mailbox,app.settings,account,password)
        try:
            raw=original_from_server(app.store,box,record['id'],folder,worker.checkpoint)
            worker.checkpoint();app.store.cache_original(record['id'],raw)
            worker.online_callback=callback;worker.online_identity=record['id']
        finally:box.close()
    app.job(work);return False
