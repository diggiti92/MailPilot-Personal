package ru.mailpilot.personal;

import java.io.IOException;
import java.io.InterruptedIOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Base64;
import java.util.Locale;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import org.json.JSONObject;
import org.json.JSONTokener;

/** Authenticated snapshots in the dedicated v2 mailbox. No mail content or passwords in records. */
final class TaskExchange {
    private TaskExchange() {}
    private static final String DOMAIN="MailPilot.Tasks.v2\n";
    private static final SecureRandom RANDOM=new SecureRandom();
    private static final int NONCE=12;

    static String domain(String account) {
        return DOMAIN+account.trim().toLowerCase(Locale.ROOT);
    }
    static byte[] secret(String account,String code) throws Exception {
        String normalized=code==null?"":code.replaceAll("[\\s-]","");
        if(!normalized.matches("[A-Za-z2-7]{20}"))throw new IOException("Введите 20 знаков кода из MailPilot на ПК");
        return sha((domain(account)+"\n"+normalized.toUpperCase(Locale.ROOT)).getBytes(StandardCharsets.UTF_8));
    }
    private static byte[] sha(byte[] bytes) throws Exception {
        return MessageDigest.getInstance("SHA-256").digest(bytes);
    }
    private static String hex(byte[] bytes) {
        StringBuilder text=new StringBuilder(bytes.length*2);
        for(byte b:bytes)text.append(Character.forDigit((b&255)>>>4,16)).append(Character.forDigit(b&15,16));
        return text.toString();
    }
    static String subject(byte[] key,String role) throws Exception {
        if(!"pc".equals(role)&&!"android".equals(role))throw new IOException("Неизвестный источник задач");
        return "MPTasks2 "+hex(sha(key)).substring(0,24)+" "+role;
    }
    private static Cipher cipher(int mode,byte[] key,byte[] nonce,String subject) throws Exception {
        if(key.length!=32)throw new IOException("Проверьте код подключения");
        Cipher aes=Cipher.getInstance("AES/GCM/NoPadding");
        aes.init(mode,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,nonce));
        aes.updateAAD(subject.getBytes(StandardCharsets.UTF_8));
        return aes;
    }
    static String encode(byte[] key,String subject,String json) throws Exception {
        byte[] raw=json.getBytes(StandardCharsets.UTF_8);
        if(raw.length>MailServer.TASK_MAX_MIME*3/4)throw new IOException("Слишком большой пакет задач");
        byte[] nonce=new byte[NONCE];
        RANDOM.nextBytes(nonce);
        byte[] encrypted=cipher(Cipher.ENCRYPT_MODE,key,nonce,subject).doFinal(raw);
        byte[] envelope=Arrays.copyOf(nonce,nonce.length+encrypted.length);
        System.arraycopy(encrypted,0,envelope,NONCE,encrypted.length);
        return Base64.getMimeEncoder(76,new byte[]{13,10}).encodeToString(envelope);
    }
    static String decode(byte[] key,String subject,String body) throws Exception {
        if(body.length()>MailServer.TASK_MAX_MIME)throw new IOException("Слишком большой пакет задач");
        byte[] data=Base64.getDecoder().decode(body.replace("\r","").replace("\n",""));
        if(data.length<NONCE+16)throw new IOException("Неполный пакет задач");
        byte[] nonce=Arrays.copyOf(data,NONCE);
        byte[] clear=cipher(Cipher.DECRYPT_MODE,key,nonce,subject).doFinal(data,NONCE,data.length-NONCE);
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(clear)).toString();
    }
    private static JSONObject read(MailServer.TaskChannel folder,byte[] key,String subject,long uid) throws Exception {
        JSONTokener json=new JSONTokener(decode(key,subject,folder.read(uid,subject)));
        Object value=json.nextValue();
        if(!(value instanceof JSONObject)||json.nextClean()!=0)throw new IOException("Неверный формат пакета задач");
        JSONObject data=(JSONObject)value;
        if(!Integer.valueOf(2).equals(data.opt("v"))||data.optJSONObject("records")==null)
            throw new IOException("Проверьте версию MailPilot на ПК");
        return data.getJSONObject("records");
    }
    private static String digest(JSONObject records) throws Exception {
        return hex(sha(records.toString().getBytes(StandardCharsets.UTF_8)));
    }
    private static void checkInterrupted() throws InterruptedIOException {
        if(Thread.currentThread().isInterrupted())throw new InterruptedIOException("Обмен задачами приостановлен");
    }
    static final class Result {
        final JSONObject cursor=new JSONObject();
        boolean received,sent;
        String message() {
            if(received&&sent)return "Изменения получены и отправлены";
            if(received)return "Задачи обновлены";
            if(sent)return "Изменения задач отправлены";
            return "Задачи уже синхронизированы";
        }
    }

    /** Caller holds the same lock as mail ingestion and changes to account settings.
     *  'last' is only the cursor of a previously authenticated pair, never server data. */
    static Result transfer(MobileStore store,MailServer box,byte[] key,JSONObject last) throws Exception {
        String account=store.account();
        if(account.trim().isEmpty())throw new IOException("Сначала подключите почту");
        String pc=subject(key,"pc"),android=subject(key,"android");
        Result result=new Result();
        checkInterrupted();
        try(MailServer.TaskChannel folder=box.taskChannel()) {
            boolean resume=last!=null && account.equals(last.optString("account")) && pc.equals(last.optString("pair"))
                && folder.validity==last.optLong("validity") && last.optLong("pc")>0;
            long next=folder.next;
            boolean idle=resume && next>0 && next==last.optLong("next");
            long pcUid=idle?last.getLong("pc"):folder.latest(pc);
            if(pcUid<=0)throw new IOException("Проверьте ящик и код подключения из MailPilot на ПК");
            long phoneUid=idle?last.getLong("android"):folder.latest(android);
            // Authenticate both roles before making any local change or publishing anything.
            JSONObject computer=resume&&pcUid==last.optLong("pc")?null:read(folder,key,pc,pcUid);
            JSONObject phone=phoneUid<=0||resume&&phoneUid==last.optLong("android")?null:read(folder,key,android,phoneUid);
            String sentDigest=phoneUid<=0?"":phone!=null?digest(phone):last.optString("digest");
            checkInterrupted();
            if(computer!=null)result.received=TaskReplica.merge(store,computer);
            if(phone!=null)result.received|=TaskReplica.merge(store,phone);
            if(TaskReplica.changed(store) || !resume) {
                JSONObject records=TaskReplica.snapshot(store);
                String fingerprint=digest(records);
                // Changing the pairing code starts a new channel. Previously acknowledged
                // local edits still need to reach a new PC, but don't echo a pure download.
                if(records.length()>0 && !sentDigest.equals(fingerprint) &&
                        (computer==null || !fingerprint.equals(digest(computer)))) {
                    checkInterrupted();
                    String json=new JSONObject().put("v",2).put("records",records).toString();
                    long appended=folder.append(account,android,encode(key,android,json));
                    // A concurrent PC append, or no UIDPLUS, requires one new search next time.
                    next=appended>0 && next==appended?appended+1:0;
                    if(appended>0)phoneUid=appended;
                    sentDigest=fingerprint;
                    result.sent=true;
                }
                TaskReplica.acknowledged(store,records);
            }
            result.cursor.put("account",account).put("pair",pc).put("validity",folder.validity)
                .put("next",next).put("pc",pcUid).put("android",phoneUid).put("digest",sentDigest);
        }
        return result;
    }
}
