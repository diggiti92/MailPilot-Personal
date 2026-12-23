package ru.mailpilot.personal;

import android.app.*;
import android.app.job.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.media.AudioAttributes;
import android.net.Uri;
import android.os.Build;
import org.json.JSONObject;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.Locale;

public final class MailJob extends JobService {
    private static final int JOB=101;
    private static final String CHANNEL="incoming-mail";
    private Thread work;

    static void schedule(Context ctx) {
        if(!ctx.getSharedPreferences("connection",Context.MODE_PRIVATE).getBoolean("autoSync",true)) {
            cancel(ctx);
            return;
        }
        JobScheduler scheduler=ctx.getSystemService(JobScheduler.class);
        if(scheduler.getPendingJob(JOB)==null) scheduler.schedule(new JobInfo.Builder(JOB,new ComponentName(ctx,MailJob.class))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPeriodic(15*60*1000L).setPersisted(true).build());
    }
    static void cancel(Context ctx){ctx.getSystemService(JobScheduler.class).cancel(JOB);}
    @Override public boolean onStartJob(JobParameters params) {
        Thread thread=new Thread(()->{
            boolean retry=false;
            try {
                MobileStore store=new MobileStore(this);
                if(store.connected() && store.settings().optBoolean("autoSync",true))store.sync();
            } catch(Exception e){retry=true;}
            boolean again=retry;
            Thread finished=Thread.currentThread();
            getMainExecutorCompat().post(()->{if(work==finished){work=null;jobFinished(params,again);}});
        },"MailPilot sync");
        work=thread;thread.start();return true;
    }
    private android.os.Handler getMainExecutorCompat() {return new android.os.Handler(getMainLooper());}
    @Override public boolean onStopJob(JobParameters params) {
        if(work!=null){work.interrupt();work=null;}
        return true;
    }
    private static String channel(Context ctx,NotificationManager manager) {
        String sound=ctx.getSharedPreferences("connection",Context.MODE_PRIVATE).getString("sound","soft");
        String channelId=CHANNEL;
        String label="Мягкий";
        switch(sound) {
            case "short": channelId+="-short"; label="Короткий"; break;
            case "bell": channelId+="-bell"; label="Колокольчик"; break;
            case "silent": channelId+="-silent"; label="Без звука"; break;
            default: sound="soft";
        }
        // Android makes the channel sound immutable once created. Keep one stable channel per choice.
        if(manager.getNotificationChannel(channelId)==null){
            NotificationChannel channel=new NotificationChannel(channelId,"Новые письма · "+label,NotificationManager.IMPORTANCE_HIGH);
            channel.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
            channel.setSound("silent".equals(sound)?null:Uri.parse("android.resource://"+ctx.getPackageName()+"/raw/mailpilot_"+sound),
                new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION).build());
            manager.createNotificationChannel(channel);
        }
        return channelId;
    }

    static void notify(Context ctx,JSONObject msg){
        if (msg.optBoolean("outgoing")) return;
        if(Build.VERSION.SDK_INT>=33 && ctx.checkSelfPermission("android.permission.POST_NOTIFICATIONS")!=PackageManager.PERMISSION_GRANTED)return;
        NotificationManager manager=ctx.getSystemService(NotificationManager.class);
        if(!manager.areNotificationsEnabled())return;
        String channelId=channel(ctx,manager);
        String id=msg.optString("id");
        Intent open=new Intent(ctx,MainActivity.class).setData(new Uri.Builder().scheme("mailpilot").authority("message").appendPath(id).build())
            .putExtra("id",id).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        NotificationLink.authorize(ctx,open);
        PendingIntent tap=PendingIntent.getActivity(ctx,0,open,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
        String who=msg.optString("contractor");
        if(who.isEmpty())who=msg.optString("originalSender");
        if(who.isEmpty())who=msg.optString("from");
        String subject=msg.optString("subject"),summary=msg.optString("summary");
        String stamp=DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm",Locale.ROOT)
                .withZone(ZoneId.of("Europe/Moscow")).format(Instant.ofEpochMilli(msg.optLong("timestamp")))+" МСК";
        String title=who.isEmpty()?"Новое письмо":who;
        String number=msg.optString("originalNumber");
        StringBuilder visible=new StringBuilder(stamp);
        if(!number.isEmpty())visible.append("  ·  № ").append(number);
        if(!subject.isEmpty()&&!summary.equals(subject))visible.append('\n').append(subject);
        if(!summary.isEmpty())visible.append('\n').append(summary);
        String body=msg.optString("body").trim();
        if(!body.isEmpty() && !body.contains(summary) && !summary.contains(body)) {
            String preview=body.substring(0,Math.min(body.length(),360)).replaceAll("\\s+"," ").trim();
            if(!preview.isEmpty() && !preview.startsWith("-----"))visible.append("\n\n").append(preview);
        }
        Notification n=new Notification.Builder(ctx,channelId).setSmallIcon(R.drawable.mail_notice)
            .setContentTitle(title).setContentText(summary.isEmpty()?subject:summary)
            .setWhen(msg.optLong("timestamp")).setShowWhen(true).setStyle(new Notification.BigTextStyle().bigText(visible.toString()))
            .setCategory(Notification.CATEGORY_EMAIL).setVisibility(Notification.VISIBILITY_PRIVATE)
            .setContentIntent(tap).setAutoCancel(true).build();
        manager.notify(id,1,n);
    }
}
