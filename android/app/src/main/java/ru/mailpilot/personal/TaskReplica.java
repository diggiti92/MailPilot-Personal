package ru.mailpilot.personal;

import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;

/** Account-local changes only. The optional encrypted transport owns all mailbox I/O. */
final class TaskReplica {
    private TaskReplica() {}

    private static final String[] STATES = {"open","doing","wait","done"};
    private static final Pattern ID = Pattern.compile("[0-9a-f]{32}");
    private static final Pattern LETTER = Pattern.compile("[sd]:[0-9a-f]{64}");
    private static final Pattern PERSONAL = Pattern.compile("p:[0-9a-f]{32}");
    private static final long DAY = 86_400_000L;

    static void init(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE IF NOT EXISTS task_replica (account TEXT NOT NULL,k TEXT NOT NULL,"
                +"stamp INTEGER NOT NULL,writer TEXT NOT NULL,wire TEXT NOT NULL,dirty INTEGER NOT NULL,"
                +"blocked INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(account,k))");
        db.execSQL("CREATE INDEX IF NOT EXISTS task_clock ON task_replica(account,stamp)");
        db.execSQL("CREATE TABLE IF NOT EXISTS task_replica_meta (name TEXT PRIMARY KEY,value TEXT NOT NULL)");
        db.execSQL("INSERT OR IGNORE INTO task_replica_meta VALUES('device',?)",
                new Object[]{UUID.randomUUID().toString().replace("-","")});
    }

    private static String meta(SQLiteDatabase db,String name) {
        try (Cursor c=db.rawQuery("SELECT value FROM task_replica_meta WHERE name=?",new String[]{name})) {
            return c.moveToFirst()?c.getString(0):"";
        }
    }

    private static boolean eligible(JSONObject m) {
        return !m.optBoolean("outgoing");
    }

    static String token(JSONObject message) {
        String source=message.opt("messageId") instanceof String ? message.optString("messageId").trim() : "";
        if (source.isEmpty()) {
            String folder=message.optString("folder");
            long validity=message.optLong("uidValidity"),uid=message.optLong("uid");
            if (folder.isEmpty() || validity<=0 || uid<=0) return "";
            source="uid:"+folder+":"+validity+":"+uid;
        }
        try {
            byte[] hash=MessageDigest.getInstance("SHA-256").digest(source.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex=new StringBuilder(64);
            for (byte b:hash) hex.append(Character.forDigit((b>>4)&15,16)).append(Character.forDigit(b&15,16));
            return hex.toString();
        } catch(NoSuchAlgorithmException impossible) { throw new AssertionError(impossible); }
    }

    private static int state(String value) {
        for(int i=0;i<STATES.length;i++) if(STATES[i].equals(value))return i;
        return -1;
    }

    private static String wireState(JSONObject row) {
        String local=row.optString("taskState");
        return local.isEmpty() || row.optBoolean("taskOff") && !row.optBoolean("manualTask")
                ? "off" : STATES[TaskModel.index(local)];
    }

    private static boolean date(String s) {
        if (s.isEmpty()) return true;
        if (s.length()!=10) return false;
        try { return LocalDate.parse(s).getYear()>0; }
        catch (RuntimeException invalid) { return false; }
    }

    private static String personalKey(String id) {
        String key=id.replaceFirst("^(?:local|personal):","").replace("-","").toLowerCase(Locale.ROOT);
        return ID.matcher(key).matches() ? "p:"+key : "";
    }

    private static String localId(String key) {
        String h=key.substring(2);
        return "local:"+h.substring(0,8)+"-"+h.substring(8,12)+"-"+h.substring(12,16)+"-"
                +h.substring(16,20)+"-"+h.substring(20);
    }

    private static boolean text(String value,int limit) {
        return value.length()<=limit && value.indexOf('\0')<0
                && StandardCharsets.UTF_8.newEncoder().canEncode(value);
    }

    /** Normalize and whitelist exactly the six fields in a personal sticker. */
    private static JSONObject personalWire(JSONObject row,boolean local) throws JSONException {
        if (row==null) return null;
        String title=row.optString("title"),notes=row.optString("notes"),project=row.optString("project");
        if (local && project.isEmpty()) project=MailRules.NO_PROJECT;
        if ((!local && !(row.opt("project") instanceof String)) || !MailRules.validProject(project))return null;
        String status=local ? STATES[TaskModel.index(row.optString("taskState"))] : row.optString("state");
        String due=row.optString(local?"dueDate":"due");
        if (!(row.opt("title") instanceof String) || title.trim().isEmpty() || !text(title,220)
                || !text(notes,3000) || !date(due) || state(status)<0) return null;
        if (!local && (row.length()!=6 || !(row.opt("notes") instanceof String) || !(row.opt("due") instanceof String)
                || !(row.opt("important") instanceof Boolean))) return null;
        return new JSONObject().put("title",title).put("notes",notes).put("project",project)
                .put("state",status).put("due",due).put("important",row.optBoolean("important"));
    }

    private static SharedPreferences legacy(MobileStore store,String account) {
        String suffix=UUID.nameUUIDFromBytes(account.toLowerCase(Locale.ROOT).getBytes(StandardCharsets.UTF_8)).toString();
        return store.context.getSharedPreferences("stickers-"+suffix,Context.MODE_PRIVATE);
    }

    private static Map<String,JSONObject> oldNotes(MobileStore store,String account) {
        Map<String,JSONObject> notes=new LinkedHashMap<>();
        for (Object saved:legacy(store,account).getAll().values()) {
            try {
                JSONObject row=new JSONObject(String.valueOf(saved));
                String key=personalKey(row.optString("id"));
                if (!key.isEmpty() && personalWire(row,true)!=null) notes.put(key,row);
            } catch(JSONException ignored) { /* One corrupt preference must not hide other stickers. */ }
        }
        return notes;
    }

    /** A UI read never waits for a network session or starts an upload. */
    static List<JSONObject> personal(MobileStore store) {
        String account=store.account();
        if (account.isEmpty()) return Collections.emptyList();
        Map<String,JSONObject> notes=meta(store.db,"seed:"+account).isEmpty()
                ?oldNotes(store,account):new LinkedHashMap<>();
        try(Cursor c=store.db.rawQuery("SELECT k,wire FROM task_replica WHERE account=? AND k GLOB 'p:*'",
                new String[]{account})) {
            while(c.moveToNext()) {
                String key=c.getString(0);
                try {
                    JSONObject value=new JSONArray(c.getString(1)).optJSONObject(2);
                    if (value==null) notes.remove(key);
                    else notes.put(key,value.put("id",localId(key)).put("dueDate",value.getString("due"))
                            .put("taskState",TaskModel.STATES[state(value.getString("state"))]));
                } catch(JSONException ignored) { /* Leave a damaged row isolated. */ }
            }
        }
        return account.equals(store.account()) ? new ArrayList<>(notes.values()) : Collections.emptyList();
    }

    private static void write(SQLiteDatabase db,String account,String key,long stamp,String device,
                              Object value,boolean dirty,boolean seed) throws JSONException {
        String wire=new JSONArray().put(stamp).put(device).put(value).toString();
        db.execSQL((seed?"INSERT OR IGNORE":"INSERT OR REPLACE")
                +" INTO task_replica(account,k,stamp,writer,wire,dirty) VALUES(?,?,?,?,?,?)",
                new Object[]{account,key,stamp,device,wire,dirty?1:0});
    }

    private static void local(MobileStore store,String key,Object value) throws JSONException {
        SQLiteDatabase db=store.db;
        String account=store.account();
        if (account.isEmpty()) throw new IllegalStateException("Нет ящика");
        try(Cursor c=db.rawQuery("SELECT wire FROM task_replica WHERE account=? AND k=? AND blocked=0",
                new String[]{account,key})) {
            if(c.moveToFirst() && new JSONArray(c.getString(0)).get(2).toString().equals(value.toString())) return;
        }
        long stamp=System.currentTimeMillis();
        try(Cursor c=db.rawQuery("SELECT MAX(stamp) FROM task_replica WHERE account=?",new String[]{account})) {
            if(c.moveToFirst()) stamp=Math.max(stamp,c.getLong(0)+1);
        }
        write(db,account,key,stamp,meta(db,"device"),value,true,false);
    }

    static void edit(MobileStore store,String owner,String id,JSONObject row) throws Exception {
        String key=personalKey(id);
        Object value=row==null ? JSONObject.NULL : personalWire(row,true);
        if (key.isEmpty() || value==null) throw new IOException("Проверьте данные задачи");
        synchronized(MobileStore.NETWORK) {
            if (owner.isEmpty() || !owner.equals(store.account())) throw new IOException("Ящик изменился");
            store.db.beginTransaction();
            try {
                local(store,key,value);
                store.db.setTransactionSuccessful();
            } finally {store.db.endTransaction();}
        }
    }

    // Called inside the same transaction that changes the local mail-cache record.
    static void status(MobileStore store,JSONObject m) throws JSONException {
        if (!eligible(m)) return;
        String token=token(m);
        if (!token.isEmpty()) local(store,"s:"+token,wireState(m));
    }

    static void deadline(MobileStore store,JSONObject m) throws JSONException {
        if (!eligible(m)) return;
        String token=token(m),due=m.optBoolean("manualDue") ? m.optString("dueDate") : "";
        if (!token.isEmpty() && date(due)) local(store,"d:"+token,due);
    }

    /** Apply cached updates before a message is stored, including mail arriving after the update. */
    static void apply(MobileStore store,JSONObject m) throws JSONException {
        String token=token(m);
        if (token.isEmpty()) return;
        SQLiteDatabase db=store.db;
        String account=store.account();
        boolean blocked=!eligible(m);
        String key=m.optString("messageId");
        if (key.isEmpty()) key=m.optString("id");
        try(Cursor c=db.rawQuery("SELECT k,wire,blocked FROM task_replica WHERE account=? AND k IN (?,?)",
                new String[]{account,"s:"+token,"d:"+token})) {
            while(c.moveToNext()) {
                String k=c.getString(0);
                if ((c.getInt(2)!=0)!=blocked) db.execSQL(
                        "UPDATE task_replica SET blocked=? WHERE account=? AND k=?",new Object[]{blocked?1:0,account,k});
                if (blocked) continue;
                String value=new JSONArray(c.getString(1)).getString(2);
                if (k.startsWith("s:")) {
                    int s=state(value);
                    if (s<0) {
                        if (m.optBoolean("manualTask")) db.delete("tasks","account=? AND key=?",new String[]{account,key});
                        m.put("taskOff",true).put("manualTask",false).put("taskState","");
                    } else {
                        String local=TaskModel.STATES[s];
                        if (!m.optBoolean("manualTask") || !local.equals(m.optString("taskState")))
                            db.execSQL("INSERT OR REPLACE INTO tasks VALUES(?,?,?)",new Object[]{account,key,local});
                        m.remove("taskOff");
                        m.put("manualTask",true).put("taskState",local);
                    }
                } else {
                    if (!m.has("autoDueDate"))
                        m.put("autoDueDate",m.optBoolean("manualDue") ? "" : m.optString("dueDate"));
                    if (value.isEmpty()) {
                        if (m.optBoolean("manualDue")) db.delete("deadlines","account=? AND key=?",new String[]{account,key});
                    } else if (!m.optBoolean("manualDue") || !value.equals(m.optString("dueDate"))) {
                        db.execSQL("INSERT OR REPLACE INTO deadlines VALUES(?,?,?)",new Object[]{account,key,value});
                    }
                    m.put("manualDue",!value.isEmpty()).put("dueDate",value.isEmpty()?m.optString("autoDueDate"):value);
                }
            }
        }
    }

    /** Give legacy manual changes low priority; automatic defaults are never exported. */
    private static void prepare(MobileStore store) throws JSONException {
        String account=store.account();
        SQLiteDatabase db=store.db;
        if (account.isEmpty() || !meta(db,"seed:"+account).isEmpty()) return;
        String device=meta(db,"device");
        db.beginTransaction();
        try {
            for(Map.Entry<String,JSONObject> entry:oldNotes(store,account).entrySet()) {
                JSONObject value=personalWire(entry.getValue(),true);
                write(db,account,entry.getKey(),1+state(value.getString("state")),device,value,true,true);
            }
            try(Cursor c=db.rawQuery("SELECT preview FROM messages WHERE account=? AND "
                    +"(instr(preview,'\"manualTask\":true')>0 OR instr(preview,'\"manualDue\":true')>0)",
                    new String[]{account})) {
                while(c.moveToNext()) {
                    JSONObject m=new JSONObject(c.getString(0));
                    if (!eligible(m)) continue;
                    String key=token(m);
                    if (key.isEmpty()) continue;
                    if (m.optBoolean("manualTask")) {
                        String status=wireState(m);
                        write(db,account,"s:"+key,Math.max(1,1+state(status)),device,status,true,true);
                    }
                    String due=m.optString("dueDate");
                    if (m.optBoolean("manualDue") && date(due))
                        write(db,account,"d:"+key,1,device,due,true,true);
                }
            }
            db.execSQL("INSERT OR REPLACE INTO task_replica_meta VALUES(?,?)",new Object[]{"seed:"+account,"1"});
            db.setTransactionSuccessful();
        } finally {db.endTransaction();}
    }

    static boolean changed(MobileStore store) throws JSONException {
        synchronized(MobileStore.NETWORK) {
            prepare(store);
            try(Cursor c=store.db.rawQuery("SELECT 1 FROM task_replica WHERE account=? AND dirty=1 AND blocked=0 LIMIT 1",
                    new String[]{store.account()})) {return c.moveToFirst();}
        }
    }

    static JSONObject snapshot(MobileStore store) throws JSONException {
        synchronized(MobileStore.NETWORK) {
            prepare(store);
            JSONObject result=new JSONObject();
            try(Cursor c=store.db.rawQuery("SELECT k,wire FROM task_replica WHERE account=? AND blocked=0 ORDER BY k",
                    new String[]{store.account()})) {
                while(c.moveToNext()) result.put(c.getString(0),new JSONArray(c.getString(1)));
            }
            return result;
        }
    }

    /** A delayed acknowledgement must not clear edits made after its snapshot. */
    static void acknowledged(MobileStore store,JSONObject snapshot) {
        synchronized(MobileStore.NETWORK) {
            SQLiteDatabase db=store.db;
            db.beginTransaction();
            try {
                String account=store.account();
                try(Cursor c=db.rawQuery("SELECT k,wire FROM task_replica WHERE account=? AND dirty=1",
                        new String[]{account})) {
                    while(c.moveToNext()) {
                        String key=c.getString(0);
                        JSONArray sent=snapshot.optJSONArray(key);
                        if (sent!=null && c.getString(1).equals(sent.toString()))
                            db.execSQL("UPDATE task_replica SET dirty=0 WHERE account=? AND k=?",new Object[]{account,key});
                    }
                }
                db.setTransactionSuccessful();
            } finally {db.endTransaction();}
        }
    }

    private static Object validated(String key,JSONArray entry,long now) throws JSONException {
        if (entry==null || entry.length()!=3 || !(entry.opt(0) instanceof Long || entry.opt(0) instanceof Integer)
                || entry.optLong(0)<1 || entry.optLong(0)>now+DAY || !(entry.opt(1) instanceof String)
                || !ID.matcher(entry.optString(1)).matches()) return null;
        if (PERSONAL.matcher(key).matches()) {
            if (entry.isNull(2)) return JSONObject.NULL;
            return personalWire(entry.optJSONObject(2),false);
        }
        if (!LETTER.matcher(key).matches() || !(entry.opt(2) instanceof String)) return null;
        String value=entry.getString(2);
        boolean valid=key.startsWith("s:") ? state(value)>=0 || "off".equals(value) : date(value);
        return valid?value:null;
    }

    private static void updateCached(MobileStore store,Set<String> changes) throws Exception {
        if(changes.isEmpty()) return;
        // A scan is needed only for a newly accepted mail update, not on normal synchronization.
        // Match previews first. Rewrite matching full rows only after the cursor has closed.
        List<String> ids=new ArrayList<>();
        try(Cursor c=store.db.rawQuery("SELECT id,preview FROM messages WHERE account=?",new String[]{store.account()})) {
            while(c.moveToNext()) if(changes.contains(token(new JSONObject(c.getString(1))))) ids.add(c.getString(0));
        }
        for(String id:ids) store.put(store.cached(id));
    }

    /** Merge independent status, deadline and sticker registers. A tombstone never expires. */
    static boolean merge(MobileStore store,JSONObject remote) throws Exception {
        synchronized(MobileStore.NETWORK) {
            prepare(store);
            String account=store.account();
            if (account.isEmpty() || remote==null || remote.length()==0) return false;
            SQLiteDatabase db=store.db;
            Set<String> letters=new HashSet<>();
            boolean applied=false;
            db.beginTransaction();
            try {
                long now=System.currentTimeMillis();
                Iterator<String> keys=remote.keys();
                while(keys.hasNext()) {
                    String k=keys.next();
                    JSONArray entry=remote.optJSONArray(k);
                    Object value=validated(k,entry,now);
                    if(value==null) continue;
                    long stamp=entry.getLong(0);
                    String writer=entry.getString(1);
                    try(Cursor c=db.rawQuery("SELECT stamp,writer FROM task_replica WHERE account=? AND k=?",
                            new String[]{account,k})) {
                        if (c.moveToFirst() && (stamp<c.getLong(0) || stamp==c.getLong(0)
                                && writer.compareTo(c.getString(1))<=0)) continue;
                    }
                    write(db,account,k,stamp,writer,value,false,false);
                    if(!k.startsWith("p:")) letters.add(k.substring(2));
                    applied=true;
                }
                updateCached(store,letters);
                db.setTransactionSuccessful();
            } finally {db.endTransaction();}
            return applied;
        }
    }
}
