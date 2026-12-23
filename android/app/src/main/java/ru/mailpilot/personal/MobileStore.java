package ru.mailpilot.personal;

import android.app.NotificationManager;
import android.content.*;
import android.database.Cursor;
import android.database.sqlite.*;
import android.net.Uri;
import org.json.*;
import java.io.*;
import java.util.*;

/** Local working cache. Mail.ru owns message content, flags and folder membership. */
public final class MobileStore {
    static final Object NETWORK = new Object();
    private static final String INBOX="INBOX";
    private static final int PAGE=25, MAX_OPEN=24 * 1024 * 1024;
    private static Database helper;
    final Context context;
    private final SharedPreferences prefs;
    final SQLiteDatabase db;

    private static final class Database extends SQLiteOpenHelper {
        Database(Context context) { super(context,"mail-working-cache.db",null,1); setWriteAheadLoggingEnabled(true); }
        @Override public void onCreate(SQLiteDatabase db) {
            db.execSQL("CREATE TABLE messages (account TEXT, id TEXT PRIMARY KEY, folder TEXT, uid INTEGER, at INTEGER, seen INTEGER, preview TEXT, data TEXT NOT NULL)");
            db.execSQL("CREATE INDEX by_folder ON messages(account,folder,uid)");
            db.execSQL("CREATE TABLE cursors (account TEXT,folder TEXT,validity INTEGER,last INTEGER,PRIMARY KEY(account,folder))");
            db.execSQL("CREATE TABLE tasks (account TEXT,key TEXT,state TEXT,PRIMARY KEY(account,key))");
            db.execSQL("CREATE TABLE deadlines (account TEXT,key TEXT,due TEXT,PRIMARY KEY(account,key))");
            db.execSQL("CREATE TABLE drafts (account TEXT,id TEXT,at INTEGER,data TEXT,PRIMARY KEY(account,id))");
        }
        @Override public void onOpen(SQLiteDatabase db) {
            super.onOpen(db);
            TaskReplica.init(db);
        }
        @Override public void onUpgrade(SQLiteDatabase db,int from,int to) { throw new IllegalStateException("Неизвестная версия локальной почты"); }
    }
    public MobileStore(Context ctx) {
        context=ctx.getApplicationContext();
        prefs=context.getSharedPreferences("connection",Context.MODE_PRIVATE);
        synchronized(MobileStore.class) { if(helper==null) helper=new Database(context); }
        db=helper.getWritableDatabase();
    }
    String account() { return prefs.getString("account",""); }
    public boolean connected() { return !account().isEmpty() && prefs.contains("secret"); }
    public JSONObject settings() throws JSONException {
        return new JSONObject().put("account",account())
            .put("notify",prefs.getBoolean("notify",false)).put("sentFolder",prefs.getString("sentFolder","Sent"))
            .put("autoSync",prefs.getBoolean("autoSync",true)).put("sound",prefs.getString("sound","soft"))
            .put("taskSync",taskSyncEnabled()).put("taskSyncError",taskSyncEnabled()?prefs.getString("taskSyncError",""):"")
            .put("lastTaskSync",taskSyncEnabled()?prefs.getLong("lastTaskSync",0):0)
            .put("lastSync",prefs.getLong("lastSync",0));
    }
    public void setAutoSync(boolean enabled) {
        prefs.edit().putBoolean("autoSync",enabled).apply();
        if(enabled && connected()) MailJob.schedule(context);
        else MailJob.cancel(context);
    }
    public void setSound(String key) {
        if(!Arrays.asList("soft","short","bell","silent").contains(key))key="soft";
        prefs.edit().putString("sound",key).apply();
    }
    public void saveSettings(String login,String password,boolean notify) throws Exception {
        synchronized(NETWORK) {
            String next=login.trim().toLowerCase(Locale.ROOT);
            boolean same=next.equals(account());
            if (!same && password.isEmpty()) throw new IOException("Введите пароль приложения Mail.ru");
            SharedPreferences.Editor edit=prefs.edit();
            if (!same || !password.isEmpty()) {
                try(MailServer check=new MailServer(next,password)) {
                    edit.putString("folders",new JSONArray(check.folders()).toString());
                    edit.putString("ruleFolders",new JSONArray(check.ruleDestinations()).toString());
                }
                edit.putString("secret",MailSecret.encrypt(next,password));
            }
            if (!same) {
                edit.remove("lastSync").remove("sentFolder");
                clearTaskPair(edit);
                context.getSystemService(NotificationManager.class).cancelAll();
            }
            if (!edit.putString("account",next).putBoolean("notify",notify).commit())
                throw new IOException("Не удалось сохранить подключение");
            MailJob.schedule(context);
        }
    }
    public void disconnect() {
        synchronized(NETWORK) {
            MailJob.cancel(context);
            prefs.edit().clear().commit();
            context.getSystemService(NotificationManager.class).cancelAll();
        }
    }
    private String password() throws Exception {
        if (!connected()) throw new IOException("Подключите ящик Mail.ru");
        return MailSecret.decrypt(account(),prefs.getString("secret",""));
    }
    private MailServer server() throws Exception { return new MailServer(account(),password()); }
    boolean taskSyncEnabled() {
        return connected() && account().equals(prefs.getString("taskSyncAccount","")) && prefs.contains("taskSyncSecret");
    }
    private static SharedPreferences.Editor clearTaskPair(SharedPreferences.Editor edit) {
        return edit.remove("taskSyncAccount").remove("taskSyncSecret").remove("taskSyncCursor")
            .remove("taskSyncError").remove("lastTaskSync");
    }
    public void unpairTasks() {
        synchronized(NETWORK) {
            clearTaskPair(prefs.edit()).apply();
            changed();
        }
    }
    public void pairTasks(String code) throws Exception {
        synchronized(NETWORK) {
            if(!connected())throw new IOException("Сначала подключите почту");
            byte[] key=TaskExchange.secret(account(),code);
            try {
                String encrypted=MailSecret.encrypt(TaskExchange.domain(account()),Base64.getEncoder().encodeToString(key));
                try(MailServer box=server()) {
                    // A wrong code must never replace a previously verified pair.
                    TaskExchange.Result result=TaskExchange.transfer(this,box,key,null);
                    if(!prefs.edit().putString("taskSyncAccount",account()).putString("taskSyncSecret",encrypted)
                            .putString("taskSyncCursor",result.cursor.toString()).remove("taskSyncError")
                            .putLong("lastTaskSync",System.currentTimeMillis()).commit())
                        throw new IOException("Не удалось сохранить подключение задач");
                }
            } catch(InterruptedIOException interrupted){throw interrupted;}
            catch(Exception e) {
                throw new IOException("Не удалось подтвердить связь. Проверьте ящик, код и подключение задач на ПК.",e);
            } finally {Arrays.fill(key,(byte)0);changed();}
        }
    }
    private IOException taskSyncError(Exception e) {
        String text="Не удалось обновить задачи. Проверьте соединение и связь с ПК. Локальные изменения сохранены.";
        prefs.edit().putString("taskSyncError",text).apply();
        return new IOException(text,e);
    }
    static final class TaskUpdate {
        final String message;
        final boolean received;
        TaskUpdate(TaskExchange.Result result) {
            message=result.message();
            received=result.received;
        }
    }
    private TaskUpdate syncTasks(MailServer box) throws Exception {
        String sealed=prefs.getString("taskSyncSecret","");
        byte[] key=Base64.getDecoder().decode(MailSecret.decrypt(TaskExchange.domain(account()),sealed));
        try {
            JSONObject last=new JSONObject(prefs.getString("taskSyncCursor","{}"));
            TaskExchange.Result result=TaskExchange.transfer(this,box,key,last);
            prefs.edit().putString("taskSyncCursor",result.cursor.toString()).remove("taskSyncError")
                .putLong("lastTaskSync",System.currentTimeMillis()).apply();
            return new TaskUpdate(result);
        } finally {Arrays.fill(key,(byte)0);}
    }
    public String syncTasks() throws Exception {
        return syncTasksFor(account()).message;
    }
    TaskUpdate syncTasksFor(String owner) throws Exception {
        synchronized(NETWORK) {
            if(!owner.equals(account()) || !taskSyncEnabled())throw new IOException("Сначала подключите обмен задачами");
            try(MailServer box=server()){
                TaskUpdate update=syncTasks(box);
                if(update.received)changed();
                return update;
            }
            catch(InterruptedIOException interrupted){throw interrupted;}
            catch(Exception e){throw taskSyncError(e);}
        }
    }
    public JSONArray folders() throws JSONException { return new JSONArray(prefs.getString("folders","[\"INBOX\"]")); }
    JSONArray rules() {
        if (account().isEmpty()) return new JSONArray();
        try { return new JSONArray(prefs.getString("rules:"+account(),"[]")); }
        catch (JSONException invalid) { return new JSONArray(); }
    }
    List<String> ruleFolders() throws JSONException {
        List<String> result=new ArrayList<>();
        JSONArray options=new JSONArray(prefs.getString("ruleFolders","[]"));
        for(int i=0;i<options.length();i++) {
            String name=options.optString(i);
            if(InboxRules.safeFolder(name) && !name.equalsIgnoreCase(prefs.getString("sentFolder","Sent"))) result.add(name);
        }
        return result;
    }
    void saveRule(int index, JSONObject item) throws Exception {
        if (!connected()) throw new IOException("Сначала подключите почту.");
        JSONArray saved=rules();
        if(index< -1 || index>=saved.length()) throw new IOException("Список правил изменился.");
        JSONObject rule=InboxRules.normalized(item,ruleFolders(),System.currentTimeMillis());
        saved.put(index==-1?saved.length():index,rule);
        saveRules(saved);
    }
    void removeRule(int index) throws Exception {
        JSONArray saved=rules();
        if (!connected() || index<0 || index>=saved.length()) throw new IOException("Список правил изменился.");
        saved.remove(index);
        saveRules(saved);
    }
    private void saveRules(JSONArray saved) throws IOException {
        if(!prefs.edit().putString("rules:"+account(),saved.toString()).remove("ruleError:"+account()).commit())
            throw new IOException("Не удалось сохранить правила.");
    }
    String ruleError() { return prefs.getString("ruleError:"+account(),""); }
    public JSONArray letters() throws JSONException {
        JSONArray items=items("SELECT preview FROM messages WHERE account=? ORDER BY at DESC,uid DESC");
        String sent=prefs.getString("sentFolder","Sent");
        for(int i=0;i<items.length();i++) {
            JSONObject row=items.getJSONObject(i);
            if(!row.has("outgoing"))row.put("outgoing",sent.equals(row.optString("folder")));
        }
        return items;
    }
    public JSONArray drafts() throws JSONException { return items("SELECT data FROM drafts WHERE account=? ORDER BY at DESC"); }
    private JSONArray items(String sql) throws JSONException {
        JSONArray result=new JSONArray();
        try(Cursor c=db.rawQuery(sql,new String[]{account()})) {
            while(c.moveToNext()) result.put(new JSONObject(c.getString(0)));
        }
        return result;
    }
    public void saveDraft(JSONObject draft) throws JSONException {
        if(draft.optString("id").isEmpty()) draft.put("id",UUID.randomUUID().toString());
        db.execSQL("INSERT OR REPLACE INTO drafts VALUES(?,?,?,?)",new Object[]{account(),draft.getString("id"),System.currentTimeMillis(),draft.toString()});
    }
    public void deleteDraft(String id) { db.delete("drafts","account=? AND id=?",new String[]{account(),id}); }
    private JSONObject stored(String id) throws Exception {
        JSONObject record=lookup(id);
        if(record!=null)return record;
        throw new IOException("Письмо перемещено или недоступно. Обновите папку.");
    }
    private JSONObject lookup(String id) throws JSONException {
        try(Cursor c=db.rawQuery("SELECT data FROM messages WHERE account=? AND id=?",new String[]{account(),id})) {
            if(c.moveToFirst()) return new JSONObject(c.getString(0));
        }
        return null;
    }
    public JSONObject cached(String id) throws Exception {return stored(id);}
    void put(JSONObject m) throws JSONException {
        TaskReplica.apply(this,m);
        JSONObject compact=new JSONObject(m.toString());
        String body=m.optString("body");
        if(body.length()>12000) {
            body=body.substring(0,12000);
            compact.put("body",body);
        }
        String full=compact.toString();
        if(body.length()>360) {
            // Task updates are derived from letters(), whose ordinary previews stop at 360.
            // Retain the current notice, excluding the quoted thread.
            int end=360;
            boolean working=!m.optBoolean("outgoing");
            String subject=m.optString("subject");
            boolean meeting=m.optBoolean("invitation") && !MailRules.COMMISSION.equals(m.optString("category"));
            if(working && (meeting || MeetingNotice.possible(subject) || MeetingNotice.possible(body))) {
                String current=MeetingNotice.currentBody(subject,body);
                if(meeting || MeetingNotice.parse(subject,current,TaskModel.received(m))!=null)
                    end=Math.max(end,body.indexOf(current)+current.length());
            }
            compact.put("body",body.substring(0,Math.min(end,body.length())));
        }
        db.execSQL("INSERT OR REPLACE INTO messages VALUES(?,?,?,?,?,?,?,?)",new Object[]{account(),m.getString("id"),m.getString("folder"),m.getLong("uid"),m.getLong("timestamp"),
            m.optBoolean("seen")?1:0,compact.toString(),full});
    }
    private long[] cursor(String folder) {
        try(Cursor c=db.rawQuery("SELECT validity,last FROM cursors WHERE account=? AND folder=?",new String[]{account(),folder})) {
            return c.moveToFirst()?new long[]{c.getLong(0),c.getLong(1)}:null;
        }
    }
    private String id(MailServer.Message m) {
        return Uri.encode(account())+"/"+Uri.encode(m.folder)+"/"+m.uidValidity+"/"+m.uid;
    }
    private static String taskKey(JSONObject m) {
        return m.optString("messageId").isEmpty()?m.optString("id"):m.optString("messageId");
    }
    private JSONObject analyze(MailServer box,MailServer.Message m,boolean fresh,boolean withCover) throws Exception {
        return analyze(box,m,fresh,withCover,null);
    }
    private JSONObject analyze(MailServer box,MailServer.Message m,boolean fresh,boolean withCover,
                               Map<String,JSONObject> pending) throws Exception {
        List<String> names=new ArrayList<>(); List<MailServer.Part> pdf=new ArrayList<>(); JSONArray parts=new JSONArray();
        for(MailServer.Part p:m.parts) {
            names.add(p.name);
            parts.put(new JSONObject().put("name",p.name).put("type",p.type).put("section",p.section).put("size",p.size));
            if(CoverReader.isPdf(p)) pdf.add(p);
        }
        boolean complete=pdf.isEmpty(); StringBuilder covers=new StringBuilder();
        if(withCover && !pdf.isEmpty() && pdf.size()<=3) {
            complete=true;
            for(MailServer.Part part:pdf) {
                if(part.size>CoverReader.MAX_BYTES*1.4){complete=false;break;}
                byte[] file;
                try {file=readPart(box,m.folder,m.uid,part,CoverReader.MAX_BYTES);}
                catch(TooLargeException ex){complete=false;break;}
                try {
                    String text=CoverReader.text(context,file);
                    if(text.length()<24){complete=false;break;}
                    covers.append(text).append('\n');
                } catch(IOException | RuntimeException ex) {complete=false;break;}
            }
        }
        MailRules.Result r=MailRules.analyze(m.subject,m.from,m.body,names,covers.toString(),m.timestamp);
        JSONObject j=new JSONObject().put("id",id(m)).put("folder",m.folder).put("uid",m.uid).put("uidValidity",m.uidValidity)
            .put("from",m.from).put("replyTo",m.replyTo).put("to",m.to).put("cc",m.cc).put("subject",m.subject).put("body",m.body)
            .put("timestamp",m.timestamp).put("date",m.date).put("seen",m.seen).put("messageId",m.messageId).put("parts",parts)
            .put("inReplyTo",m.inReplyTo).put("references",m.references).put("originalSender",r.originalSender)
            .put("project",r.project).put("contractor",r.contractor).put("originalNumber",r.originalNumber).put("originalDate",r.originalDate)
            .put("code",r.code).put("revision",r.revision).put("category",r.category).put("summary",r.summary).put("action",r.action)
            .put("dueDate",r.dueDate).put("eventDate",r.eventDate).put("eventTime",r.eventTime)
            .put("review",r.review).put("invitation",r.invitation)
            .put("isNew",fresh);
        boolean outgoing=m.folder.equals(prefs.getString("sentFolder","Sent"))
                || !INBOX.equalsIgnoreCase(m.folder) && ownAddress(m.from);
        j.put("outgoing",outgoing);
        RegistryData.annotate(j, covers.toString());
        JSONObject previous=lookup(j.getString("id"));
        if(previous!=null && previous.optJSONObject("_registry")!=null &&
                previous.optJSONObject("_registry").optBoolean("pdf") &&
                (!complete || covers.length()==0)) {
            // Opening an offline, encrypted or oversized cover must not erase a verified revision.
            for(String key:Arrays.asList("_registry","project","category","contractor","originalNumber","originalDate",
                    "code","revision","summary","action","review","invitation","eventDate","eventTime","dueDate"))
                if(previous.has(key))j.put(key,previous.get(key));
        }
        if(outgoing)j.put("review",false).put("invitation",false).put("dueDate","");
        String task=(j.optBoolean("review")||j.optBoolean("invitation"))?"Открыта":"";
        try(Cursor c=db.rawQuery("SELECT state FROM tasks WHERE account=? AND key=?",new String[]{account(),taskKey(j)})) {
            if(c.moveToFirst()) {
                task=c.getString(0);
                j.put("manualTask",true);
            }
        }
        j.put("autoDueDate",j.optString("dueDate"));
        try(Cursor c=db.rawQuery("SELECT due FROM deadlines WHERE account=? AND key=?",new String[]{account(),taskKey(j)})) {
            if(c.moveToFirst()) j.put("dueDate",c.getString(0)).put("manualDue",true);
        }
        j.put("taskState",task);
        InboxRules.retain(j,previous);
        if (pending!=null && fresh && previous==null && prefs.getLong("lastSync",0)>0 && !ownAddress(m.from)) {
            JSONObject rule=InboxRules.first(rules(),j,m.receivedAt,covers.toString());
            if(rule!=null) {
                InboxRules.label(j,rule);
                pending.put(j.getString("id"),rule);
            }
        }
        return j;
    }
    private boolean ownAddress(String value) {
        String addr=value.trim().toLowerCase(Locale.ROOT);
        return addr.equals(account()) || addr.endsWith("<"+account()+">");
    }
    public void sync() throws Exception {
        synchronized(NETWORK) {
            try(MailServer box=server()) {sync(box);}
        }
    }
    void sync(MailServer box) throws Exception {
        try {
            List<String> folders=box.folders();
            String sent=box.sentFolder();
            prefs.edit().putString("folders",new JSONArray(folders).toString()).putString("sentFolder",sent)
                    .putString("ruleFolders",new JSONArray(box.ruleDestinations()).toString()).apply();
            refresh(box,INBOX);
            refresh(box,sent);
            prefs.edit().putLong("lastSync",System.currentTimeMillis()).apply();
            if(taskSyncEnabled()) {
                try {syncTasks(box);}
                catch(InterruptedIOException interrupted){throw interrupted;}
                catch(Exception e){taskSyncError(e);}
            }
        } finally { changed(); }
    }
    private static void checkInterrupted() throws InterruptedIOException {
        if(Thread.currentThread().isInterrupted())throw new InterruptedIOException("Обновление приостановлено");
    }
    private void changed() { context.sendBroadcast(new Intent("ru.mailpilot.personal.MAIL_UPDATED").setPackage(context.getPackageName())); }
    public void refreshFolder(String folder) throws Exception {
        synchronized(NETWORK) { try(MailServer box=server()){
            refresh(box,folder);
        } }
    }
    private void refresh(MailServer box,String folder) throws Exception {
        refresh(box,folder,null);
    }
    private void refresh(MailServer box,String folder,BulkMoves moved) throws Exception {
        long valid=box.uidValidity(folder);
        if(moved!=null && valid!=moved.validity)throw new IOException("Папка назначения изменилась");
        long[] bookmark=cursor(folder);
        boolean baseline=bookmark==null || bookmark[0]!=valid;
        String startKey="inboxStart:"+account();
        if(baseline && INBOX.equalsIgnoreCase(folder)) prefs.edit().putLong(startKey,System.currentTimeMillis()/1000*1000).apply();
        boolean pagingMoves=baseline && moved!=null && moved.count>PAGE;
        long last=baseline?(pagingMoves?moved.before:0):bookmark[1];
        List<MailServer.Message> page=baseline&&!pagingMoves?box.latest(folder,PAGE):box.after(folder,last,PAGE);
        int rounds=0;
        while(true) {
            List<JSONObject> records=new ArrayList<>();
            Map<String,JSONObject> pending=new HashMap<>();
            for(MailServer.Message m:page) {
                if(Thread.currentThread().isInterrupted())throw new InterruptedIOException("Обновление приостановлено");
                JSONObject prior=moved==null?null:moved.match(m);
                boolean fresh=prior==null && !baseline && INBOX.equalsIgnoreCase(folder) && m.timestamp>=prefs.getLong(startKey,0);
                JSONObject j;
                if(prior==null)j=analyze(box,m,fresh,fresh,pending);
                else {
                    // A server move assigns a new UID. Keep the existing cover facts and task edits.
                    j=prior.put("id",id(m)).put("folder",folder).put("uidValidity",valid).put("uid",m.uid)
                        .put("seen",m.seen).put("isNew",false);
                    boolean outgoing=folder.equals(prefs.getString("sentFolder","Sent"))
                            || !INBOX.equalsIgnoreCase(folder) && ownAddress(m.from);
                    j.put("outgoing",outgoing);
                    if(outgoing && !j.optBoolean("manualTask"))j.put("taskState","").put("review",false)
                            .put("invitation",false).put("dueDate","");
                }
                records.add(j);
                last=Math.max(last,m.uid);
            }
            db.beginTransaction();
            try {
                if(baseline && bookmark!=null && rounds==0)db.delete("messages","account=? AND folder=?",new String[]{account(),folder});
                for(JSONObject j:records) put(j);
                db.execSQL("INSERT OR REPLACE INTO cursors VALUES(?,?,?,?)",new Object[]{account(),folder,valid,last});
                db.setTransactionSuccessful();
            } finally { db.endTransaction(); }
            if(baseline && rounds==0) prefs.edit().putLong(floorKey(folder,valid),page.isEmpty()?Long.MAX_VALUE:page.get(pagingMoves?0:page.size()-1).uid).apply();
            // Commit the inbox cursor before any server change. A repeated sync cannot replay a rule.
            for(JSONObject j:records) {
                JSONObject rule=pending.get(j.getString("id"));
                if(rule!=null) applyRule(box,j,rule);
                if(j.optBoolean("isNew") && prefs.getBoolean("notify",false)) MailJob.notify(context,j);
            }
            if((baseline&&!pagingMoves)||page.size()<PAGE||++rounds>=4 && (moved==null||moved.count==0))break;
            page=box.after(folder,last,PAGE);
        }
        reconcile(box,folder);
    }
    private void applyRule(MailServer box,JSONObject row,JSONObject rule) throws InterruptedIOException {
        String destination=rule.optString("folder");
        if(destination.isEmpty() && !rule.optBoolean("read")) return;
        if(!INBOX.equalsIgnoreCase(row.optString("folder")) || row.optBoolean("outgoing")) return;
        JSONArray latest=rules();
        boolean active=false;
        for(int i=0;i<latest.length();i++)
            if(rule.toString().equals(latest.optString(i))) {active=true;break;}
        if(!active)return;
        checkInterrupted();
        try {
            verify(box,row);
            if(!destination.isEmpty()) {
                if(!ruleFolders().contains(destination)) throw new IOException();
                box.verifyRuleDestination(destination);
            }
            if(rule.optBoolean("read")) {
                if(!row.optBoolean("seen"))box.seen(row.getString("folder"),row.getLong("uid"),true);
                put(row.put("seen",true).put("isNew",false));
            }
            if(!destination.isEmpty()) {
                bulk(box,Collections.singletonList(row),destination,null);
                row.put("isNew",false);
            }
        } catch(InterruptedIOException interrupted) { throw interrupted; }
        catch(Exception failure) {
            prefs.edit().putString("ruleError:"+account(),"Не удалось полностью применить правило «"+
                    rule.optString("name")+"». Проверьте письмо в почте и доступность папки. Автоповтора не будет.").apply();
        }
    }
    private void reconcile(MailServer box,String folder) throws Exception {
        List<Long> uids=new ArrayList<>(); Map<Long,Boolean> cached=new HashMap<>(); Map<Long,String> ids=new HashMap<>();
        try(Cursor c=db.rawQuery("SELECT uid,seen,id FROM messages WHERE account=? AND folder=?",new String[]{account(),folder})) {
            while(c.moveToNext()){long uid=c.getLong(0);uids.add(uid);cached.put(uid,c.getInt(1)!=0);ids.put(uid,c.getString(2));}
        }
        Map<Long,Boolean> live=box.flags(folder,uids);
        db.beginTransaction();
        try {
            for(long uid:uids) {
                Boolean flag=live.get(uid);
                if(flag==null) db.delete("messages","id=?",new String[]{ids.get(uid)});
                else if(!flag.equals(cached.get(uid))) put(stored(ids.get(uid)).put("seen",flag));
            }
            db.setTransactionSuccessful();
        } finally {db.endTransaction();}
    }
    private void remove(JSONObject m) { db.delete("messages","account=? AND id=?",new String[]{account(),m.optString("id")}); }
    private static void verify(MailServer box,JSONObject m) throws Exception {box.verify(m.getString("folder"),m.getLong("uidValidity"));}
    private String floorKey(String folder,long validity) {return "oldest:"+account()+":"+validity+":"+folder;}
    public void loadOlder(String folder) throws Exception {
        synchronized(NETWORK){try(MailServer box=server()){
            long[] c=cursor(folder); if(c==null || c[0]!=box.uidValidity(folder)){refresh(box,folder);return;}
            long first;
            try(Cursor q=db.rawQuery("SELECT min(uid) FROM messages WHERE account=? AND folder=?",new String[]{account(),folder})){
                q.moveToFirst();first=q.isNull(0)?Long.MAX_VALUE:q.getLong(0);
            }
            String key=floorKey(folder,c[0]);
            first=prefs.getLong(key,first);
            long floor=first;
            for(MailServer.Message m:box.older(folder,first,PAGE)) {
                if(lookup(id(m))==null)put(analyze(box,m,false,false));
                floor=Math.min(floor,m.uid);
            }
            prefs.edit().putLong(key,floor).apply();
        }}
    }
    public JSONObject open(JSONObject msg) throws Exception {
        synchronized(NETWORK){try(MailServer box=server()){
            JSONObject saved=stored(msg.getString("id"));verify(box,saved);
            String folder=saved.getString("folder");
            JSONObject full=analyze(box,box.get(folder,saved.getLong("uid")),saved.optBoolean("isNew"),true);
            put(full);return full;
        }}
    }
    public void setRead(JSONObject msg,boolean read) throws Exception {
        synchronized(NETWORK){try(MailServer box=server()){
            JSONObject saved=stored(msg.getString("id"));verify(box,saved);
            box.seen(saved.getString("folder"),saved.getLong("uid"),read);
            put(saved.put("seen",read));
        }}
    }
    public void move(JSONObject msg,String destination) throws Exception {
        bulk(Collections.singletonList(msg),destination,null);
    }
    private static final class BulkMoves {
        final long validity,before;
        final Map<String,Deque<JSONObject>> originals=new HashMap<>();
        int count;
        BulkMoves(MailServer box,String folder) throws Exception {
            validity=box.uidValidity(folder);
            before=box.newestUid(folder);
        }
        void add(JSONObject item) {
            String key=item.optString("messageId")+'\n'+item.optString("subject")+'\n'+item.optString("from");
            originals.computeIfAbsent(key,k->new ArrayDeque<>()).add(item);
            count++;
        }
        JSONObject match(MailServer.Message m) {
            if(m.uid<=before)return null;
            Deque<JSONObject> items=originals.get(m.messageId+'\n'+m.subject+'\n'+m.from);
            if(items==null||items.isEmpty())return null;
            count--;
            return items.removeFirst();
        }
    }
    /** One authenticated session, one action. Each successful UID is committed independently. */
    public int bulk(List<JSONObject> source,String destination,Boolean seen) throws Exception {
        synchronized(NETWORK) {
            if(source==null||source.isEmpty())return 0;
            try(MailServer box=server()){return bulk(box,source,destination,seen);}
            finally{changed();}
        }
    }
    int bulk(MailServer box,List<JSONObject> source,String destination,Boolean seen) throws Exception {
        boolean moving=destination!=null&&!destination.isEmpty();
        if(moving==(seen!=null))throw new IOException("Выберите одно действие для писем");
        if(moving && (MailServer.serviceFolder(destination)||!box.folders().contains(destination)))
            throw new IOException("Выберите существующую рабочую папку");
        Set<String> ids=new LinkedHashSet<>();
        for(JSONObject item:source) {
            String id=item==null?"":item.optString("id");
            if(account().isEmpty()||!id.startsWith(Uri.encode(account())+"/"))
                throw new IOException("Выбраны письма другого аккаунта. Обновите список.");
            ids.add(id);
        }
        if(ids.isEmpty())return 0;
        BulkMoves moved=moving?new BulkMoves(box,destination):null;
        int processed=0,skipped=0;
        Exception failure=null;
        for(String id:ids) {
            try {
                checkInterrupted();
                JSONObject saved=stored(id);
                String folder=saved.getString("folder");
                long uid=saved.getLong("uid");
                if(MailServer.serviceFolder(folder)||uid<=0||uid>0xffff_ffffL)throw new IOException("Письмо недоступно");
                if(moving && destination.equals(folder)){skipped++;continue;}
                verify(box,saved);
                if(moving) {
                    box.move(folder,uid,destination);
                    moved.add(saved);
                    remove(saved);
                } else {
                    box.seen(folder,uid,seen);
                    put(saved.put("seen",seen));
                }
                processed++;
            } catch(Exception error){failure=error;break;}
        }
        if(moving && moved.count>0) {
            try {refresh(box,destination,moved);}
            catch(Exception refreshFailure) {
                throw new IOException("Перенесено "+processed+" из "+(ids.size()-skipped)+
                    ". Обновите папку назначения для проверки результата.",refreshFailure);
            }
        }
        if(failure!=null)throw new IOException("Обработано "+processed+" из "+(ids.size()-skipped)+
            ". Обновите папку и проверьте оставшиеся письма перед повтором.",failure);
        return processed;
    }
    public void createFolder(String folder) throws Exception {
        synchronized(NETWORK){try(MailServer box=server()){
            box.createFolder(folder);prefs.edit().putString("folders",new JSONArray(box.folders()).toString())
                    .putString("ruleFolders",new JSONArray(box.ruleDestinations()).toString()).apply();
        }}
    }
    public void setTask(JSONObject msg,String state) throws Exception {
        setTasks(Collections.singletonList(msg),state);
    }
    public void setTasks(List<JSONObject> source,String state) throws Exception {
        synchronized(NETWORK){
            db.beginTransaction();
            try {
                for(JSONObject msg:source) {
                    JSONObject saved=stored(msg.getString("id"));
                    db.execSQL("INSERT OR REPLACE INTO tasks VALUES(?,?,?)",new Object[]{account(),taskKey(saved),state});
                    saved.put("taskState",state).put("manualTask",true);
                    TaskReplica.status(this,saved);
                    put(saved);
                }
                db.setTransactionSuccessful();
            }finally{db.endTransaction();}
        }
    }
    public void setTaskDue(JSONObject msg,String due) throws Exception {
        setTasksDue(Collections.singletonList(msg),due);
    }
    public void setTasksDue(List<JSONObject> source,String due) throws Exception {
        synchronized(NETWORK) {
            if(!due.isEmpty())java.time.LocalDate.parse(due);
            db.beginTransaction();
            try {
                for(JSONObject msg:source) {
                    JSONObject saved=stored(msg.getString("id"));String key=taskKey(saved);
                    if(due.isEmpty())db.delete("deadlines","account=? AND key=?",new String[]{account(),key});
                    else db.execSQL("INSERT OR REPLACE INTO deadlines VALUES(?,?,?)",new Object[]{account(),key,due});
                    if(!saved.has("autoDueDate"))saved.put("autoDueDate",saved.optString("dueDate"));
                    saved.put("manualDue",!due.isEmpty()).put("dueDate",due.isEmpty()?saved.optString("autoDueDate"):due);
                    TaskReplica.deadline(this,saved);
                    put(saved);
                }
                db.setTransactionSuccessful();
            } finally {db.endTransaction();}
        }
    }
    private static final class TooLargeException extends IOException {
        TooLargeException(int max){super("Вложение превышает "+(max/1024/1024)+" МБ");}
    }
    private static byte[] readPart(MailServer server,String folder,long uid,MailServer.Part part,int max) throws Exception {
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        OutputStream bounded=new OutputStream(){
            @Override public void write(int b) throws IOException {if(bytes.size()>=max)throw tooLarge();bytes.write(b);}
            @Override public void write(byte[] b,int off,int len) throws IOException {
                if(len>max-bytes.size())throw tooLarge();bytes.write(b,off,len);
            }
            private IOException tooLarge(){return new TooLargeException(max);}
        };
        server.attachment(folder,uid,part,bounded);return bytes.toByteArray();
    }
    public byte[] attachment(JSONObject msg,int index) throws Exception {
        synchronized(NETWORK){try(MailServer box=server()){
            JSONObject saved=stored(msg.getString("id"));verify(box,saved);
            JSONObject p=saved.getJSONArray("parts").getJSONObject(index);
            return readPart(box,saved.getString("folder"),saved.getLong("uid"),
                new MailServer.Part(p.getString("name"),p.getString("type"),p.getString("section"),p.optLong("size")),MAX_OPEN);
        }}
    }
    public void send(JSONObject draft) throws Exception {
        synchronized(NETWORK){
            List<MailServer.FileData> files=new ArrayList<>();
            JSONArray attachments=draft.optJSONArray("attachments");
            long forwarded=0;
            for(int i=0;attachments!=null && i<attachments.length();i++){
                JSONObject a=attachments.getJSONObject(i);String name=a.optString("name","Вложение"),type=a.optString("type","application/octet-stream");
                if(a.has("sourceId")) {
                    byte[] bytes=attachment(stored(a.getString("sourceId")),a.getInt("index"));forwarded+=bytes.length;
                    if(forwarded>MAX_OPEN) throw new IOException("Общий размер вложений для пересылки превышает 24 МБ");
                    files.add(new MailServer.FileData(name,type,bytes));
                } else {
                    Uri uri=Uri.parse(a.getString("uri"));
                    if(!"content".equals(uri.getScheme()))throw new IOException("Повторно выберите файл");
                    files.add(new MailServer.FileData(name,type,()->{
                        InputStream stream=context.getContentResolver().openInputStream(uri);
                        if(stream==null)throw new FileNotFoundException(name);
                        return stream;
                    }));
                }
            }
            try { MailServer.send(account(),password(),draft.optString("to"),draft.optString("cc"),draft.optString("subject"),
                    draft.optString("body"),files,draft.optString("inReplyTo")); }
            catch(MailServer.DeliveredException delivered){deleteDraft(draft.optString("id"));throw delivered;}
            deleteDraft(draft.optString("id"));
        }
    }
}
