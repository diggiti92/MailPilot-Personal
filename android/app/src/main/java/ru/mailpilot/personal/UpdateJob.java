package ru.mailpilot.personal;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.ConnectivityManager;
import android.os.Build;
import android.os.Handler;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;

/** Independent of mail polling. A verified APK may be cached, but never installed by a job. */
public final class UpdateJob extends JobService {
    static final int PERIODIC=111, START=112;
    static final long INTERVAL=12L*60*60*1000;
    private static final String MANIFEST="signed";
    private static final Object CHANNEL_LOCK=new Object();
    private Thread work;

    static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("program_updates",MODE_PRIVATE);
    }

    static boolean enabled(Context context) { return prefs(context).getBoolean("enabled",true); }
    static boolean beta(Context context) { return prefs(context).getBoolean("beta",false); }

    static void setBeta(Context context,boolean beta) {
        synchronized (CHANNEL_LOCK) {
            if (beta==beta(context)) return;
            prefs(context).edit().putBoolean("beta",beta).remove(MANIFEST).remove("checked").remove("ready").apply();
        }
        schedule(context);
    }

    static void schedule(Context context) {
        JobScheduler scheduler=context.getSystemService(JobScheduler.class);
        if (scheduler==null) return;
        try {
            if (!enabled(context)) {
                scheduler.cancel(PERIODIC);
                scheduler.cancel(START);
                return;
            }
            ComponentName name=new ComponentName(context,UpdateJob.class);
            if (scheduler.getPendingJob(PERIODIC)==null) {
                scheduler.schedule(new JobInfo.Builder(PERIODIC,name)
                        .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                        .setPeriodic(INTERVAL).setPersisted(true).build());
            }
            if (due(context) && scheduler.getPendingJob(START)==null) {
                scheduler.schedule(new JobInfo.Builder(START,name)
                        .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build());
            }
        } catch (RuntimeException unavailable) {
            // Foreground checks remain available on devices with restricted background jobs.
        }
    }

    static boolean due(Context context) {
        long elapsed=System.currentTimeMillis()-prefs(context).getLong("checked",0);
        return elapsed<0 || elapsed>=INTERVAL;
    }

    @Override public boolean onStartJob(JobParameters params) {
        if (work!=null || !enabled(this)) return false;
        work=new Thread(()->{
            boolean retry=false;
            try {
                check(this,true);
            } catch (Exception failed) { retry=true; }
            boolean again=retry;
            Thread current=Thread.currentThread();
            new Handler(getMainLooper()).post(()->{
                if (current==work) { work=null; jobFinished(params,again); }
            });
        },"MailPilot releases");
        work.start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) {
        if (work!=null) work.interrupt();
        work=null;
        return enabled(this);
    }

    private static long code(PackageInfo info) {
        return Build.VERSION.SDK_INT>=28 ? info.getLongVersionCode() : info.versionCode;
    }

    private static PackageInfo installed(Context context, int flags) throws Exception {
        return context.getPackageManager().getPackageInfo(context.getPackageName(),flags);
    }

    static String current(Context context) {
        try { return installed(context,0).versionName; }
        catch (Exception failure) { return ""; }
    }

    private static ReleaseFeed newer(Context context, ReleaseFeed feed) throws Exception {
        if (feed.beta && !beta(context)) return null;
        PackageInfo here=installed(context,0);
        return feed.newer(here.versionName,code(here)) ? feed : null;
    }

    static ReleaseFeed available(Context context) {
        String signed=prefs(context).getString(MANIFEST,null);
        if (signed==null) return null;
        try { return newer(context,ReleaseFeed.decode(signed,ReleaseFeed.PUBLIC_KEY)); }
        catch (Exception ignored) { return null; }
    }

    static File cache(Context context, ReleaseFeed feed) {
        return new File(new File(context.getCacheDir(),"personal-updates"),feed.version+".apk");
    }

    static boolean ready(Context context, ReleaseFeed feed) {
        return cache(context,feed).length()==feed.size;
    }

    static synchronized ReleaseFeed check(Context context, boolean automatic) throws Exception {
        if (automatic && (!enabled(context) || Thread.currentThread().isInterrupted())) return null;
        boolean includeBeta=beta(context);
        ReleaseFeed latest=ReleaseFeed.latest(includeBeta,ReleaseFeed.PUBLIC_KEY,ReleaseFeed::fetch);
        ReleaseFeed update=newer(context,latest);
        // Never block a settings change on the network, or publish a stale result after switching channels.
        synchronized (CHANNEL_LOCK) {
            if (includeBeta!=beta(context)) return null;
            if (automatic && (!enabled(context) || Thread.currentThread().isInterrupted())) return null;
            SharedPreferences.Editor edit=prefs(context).edit().putLong("checked",System.currentTimeMillis());
            if (update==null) edit.remove(MANIFEST);
            else edit.putString(MANIFEST,update.envelope);
            edit.apply();
        }
        File dir=new File(context.getCacheDir(),"personal-updates");
        File[] cacheFiles=dir.listFiles();
        if (cacheFiles!=null) {
            for (File old : cacheFiles) {
                if (old.isFile() && (update==null || !old.equals(cache(context,update)))) old.delete();
            }
        }
        ConnectivityManager network=context.getSystemService(ConnectivityManager.class);
        if (automatic && update!=null && enabled(context) && network!=null && !network.isActiveNetworkMetered()) {
            prepare(context,update);
            prefs(context).edit().putLong("ready",System.currentTimeMillis()).apply();
        }
        return update;
    }

    static synchronized File prepare(Context context, ReleaseFeed feed) throws Exception {
        ReleaseFeed active=available(context);
        if (active==null || !feed.version.equals(active.version) || !feed.hash.equals(active.hash))
            throw new IOException("Сведения о версии изменились");
        File apk=cache(context,feed);
        if (apk.isFile()) {
            try (FileInputStream in=new FileInputStream(apk)) {
                feed.verify(in);
                checkPackage(context,feed,apk);
                return apk;
            } catch (Exception invalid) {
                if (!apk.delete()) throw invalid;
            }
        }
        File dir=apk.getParentFile();
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException();
        File temporary=File.createTempFile("download-",".apk",dir);
        try {
            try (FileOutputStream stream=new FileOutputStream(temporary)) {
                feed.download(stream);
                stream.getFD().sync();
            }
            checkPackage(context,feed,temporary);
            Files.move(temporary.toPath(),apk.toPath(),StandardCopyOption.ATOMIC_MOVE);
            return apk;
        } finally { temporary.delete(); }
    }

    private static Signature[] signers(PackageInfo info) throws IOException {
        if (Build.VERSION.SDK_INT<28) return info.signatures;
        if (info.signingInfo==null) throw new IOException("Подпись APK отсутствует");
        return info.signingInfo.getApkContentsSigners();
    }

    static void checkPackage(Context context, ReleaseFeed feed, File apk) throws Exception {
        int flags=Build.VERSION.SDK_INT>=28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES;
        PackageInfo here=installed(context,flags);
        PackageInfo candidate=context.getPackageManager().getPackageArchiveInfo(apk.getAbsolutePath(),flags);
        if (candidate==null || !context.getPackageName().equals(candidate.packageName) ||
                !feed.version.equals(candidate.versionName) || feed.code!=code(candidate) ||
                !feed.newer(here.versionName,code(here))) throw new IOException("Несовместимый APK");
        Signature[] expected=signers(here), actual=signers(candidate);
        if (expected==null || actual==null || expected.length!=1 || actual.length!=1 ||
                !expected[0].equals(actual[0])) throw new IOException("Неверная подпись APK");
    }
}
