package ru.mailpilot.personal;

import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.net.Uri;
import android.provider.Settings;
import android.view.View;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.text.DateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Update checking is available before login and never reads the account or talks to the mail server. */
final class UpdatePanel {
    private final MailLayout ui;
    private final Context app;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final SharedPreferences.OnSharedPreferenceChangeListener listener=(p,key)->draw();
    private TextView status, check, action;
    private CheckBox beta;
    private boolean foreground, busy;
    private String progress="";
    private ReleaseFeed permissionPending;

    UpdatePanel(MailLayout ui) {
        this.ui=ui;
        app=ui.getApplicationContext();
    }

    void resume() {
        foreground=true;
        UpdateJob.prefs(app).registerOnSharedPreferenceChangeListener(listener);
        draw();
        if (permissionPending!=null) {
            ReleaseFeed update=permissionPending;
            permissionPending=null;
            if (canInstall()) startInstall(update);
        }
    }

    void pause() {
        foreground=false;
        UpdateJob.prefs(app).unregisterOnSharedPreferenceChangeListener(listener);
    }
    void close() { worker.shutdownNow(); }
    void detach() { action=check=status=null; beta=null; }

    void banner() {
        action=ui.button("",ui.TEAL,ui.LIGHT_TEAL,this::offer);
        ui.root.addView(action,1,new LinearLayout.LayoutParams(MailLayout.FILL,MailLayout.WRAP));
        draw();
    }

    void settings(LinearLayout form) {
        ui.gap(form,12);
        LinearLayout box=ui.card(form);
        box.addView(ui.label("О программе",18,ui.INK,true));
        ui.gap(box,5);
        box.addView(ui.label("MailPilot · Android · "+UpdateJob.current(app),14,ui.MUTED,false));
        CheckBox toggle=new CheckBox(ui);
        toggle.setText("Проверять обновления автоматически");
        toggle.setTextSize(15);
        toggle.setTextColor(ui.INK);
        toggle.setMinHeight(ui.dp(48));
        toggle.setChecked(UpdateJob.enabled(app));
        toggle.setOnCheckedChangeListener((button,enabled)->{
            UpdateJob.prefs(app).edit().putBoolean("enabled",enabled).apply();
            UpdateJob.schedule(app);
        });
        box.addView(toggle);
        box.addView(ui.label("Проверка на GitHub дважды в день. В безлимитной сети новая версия загружается автоматически. Установку нужно подтвердить в Android.",14,ui.MUTED,false));
        beta=new CheckBox(ui);
        beta.setText("Получать тестовые версии");
        beta.setTextSize(15);
        beta.setTextColor(ui.INK);
        beta.setMinHeight(ui.dp(48));
        beta.setChecked(UpdateJob.beta(app));
        beta.setOnCheckedChangeListener((button,enabled)->UpdateJob.setBeta(app,enabled));
        box.addView(beta);
        box.addView(ui.label("По умолчанию доступны только стабильные версии. Тестовые выпуски могут содержать ошибки. Если отключить их, MailPilot дождётся следующей стабильной версии.",14,ui.MUTED,false));
        ui.gap(box,9);
        status=ui.label("",14,ui.INK,false);
        box.addView(status);
        ui.gap(box,8);
        action=ui.button("",ui.PRIMARY_TEXT,ui.TEAL,this::offer);
        check=ui.button("Проверить обновления",ui.TEAL,ui.LIGHT_TEAL,this::check);
        box.addView(action,MailLayout.FILL,MailLayout.WRAP);
        ui.gap(box,5);
        box.addView(check,MailLayout.FILL,MailLayout.WRAP);
        ui.gap(box,12);
        box.addView(ui.label("© 2026 MailPilot Personal contributors. Свободное ПО по лицензии GNU AGPL v3. Программа поставляется без гарантий в пределах, допускаемых законом.",13,ui.MUTED,false));
        ui.gap(box,4);
        String tag="v"+UpdateJob.current(app);
        box.addView(ui.button("Лицензия GNU AGPL v3",ui.TEAL,ui.PAPER,this::license));
        box.addView(ui.button("Исходный код",ui.TEAL,ui.PAPER,()->open(ReleaseFeed.REPO+"/tree/"+tag)));
        box.addView(ui.button("Сторонние компоненты",ui.TEAL,ui.PAPER,()->open(ReleaseFeed.REPO+"/blob/"+tag+"/notices/THIRD_PARTY_NOTICES.md")));
        ui.gap(box,8);
        ui.divider(box);
        ui.gap(box,12);
        box.addView(ui.label("MailPilot бесплатен. Поддержка добровольная и не влияет на доступ к функциям. Кнопка откроет CloudTips в браузере.",14,ui.MUTED,false));
        ui.gap(box,8);
        box.addView(ui.button("Поддержать MailPilot",ui.TEAL,ui.LIGHT_TEAL,this::support),MailLayout.FILL,MailLayout.WRAP);
        draw();
    }

    private void draw() {
        if (action==null) return;
        ReleaseFeed update=UpdateJob.available(app);
        action.setVisibility(update==null ? View.GONE : View.VISIBLE);
        action.setEnabled(!busy);
        if (update!=null) {
            String title=UpdateJob.ready(app,update) ? "Установить " : "Загрузить ";
            action.setText(busy ? progress : title+name(update));
        }
        if (check==null) return;
        check.setEnabled(!busy);
        beta.setEnabled(!busy);
        long last=UpdateJob.prefs(app).getLong("checked",0);
        String details=last==0 ? "Обновления ещё не проверялись." :
            "Последняя проверка · "+DateFormat.getDateTimeInstance(DateFormat.SHORT,DateFormat.SHORT).format(new Date(last));
        status.setText(busy ? progress : update==null ? details : name(update)+" · "+size(update)+changes(update));
    }

    private static String name(ReleaseFeed update) {
        return "MailPilot "+update.version+(update.beta ? " · тестовая версия" : "");
    }

    static String changes(ReleaseFeed update) {
        return update.notes.isEmpty() ? "" : "\n\nЧто нового\n"+update.notes;
    }

    private static String size(ReleaseFeed update) {
        return String.format(Locale.getDefault(),"%.1f МБ",update.size/1048576d);
    }
    private void notice(String message) { Toast.makeText(ui,message,Toast.LENGTH_LONG).show(); }
    private boolean visible() { return foreground && !ui.isFinishing() && !ui.isDestroyed(); }
    private void open(String url) {
        try { ui.startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(url))); }
        catch (RuntimeException blocked) { notice("Не удалось открыть ссылку"); }
    }

    private void support() {
        // Ask Android to use a browser for this fixed public link. Never pass account or device details.
        Intent page=new Intent(Intent.ACTION_VIEW,Uri.parse("https://pay.cloudtips.ru/p/2e23af2f"));
        page.setSelector(new Intent(Intent.ACTION_VIEW,Uri.parse("https:")).addCategory(Intent.CATEGORY_BROWSABLE));
        try { ui.startActivity(page); }
        catch (RuntimeException blocked) { notice("Не удалось открыть страницу в браузере"); }
    }

    private void license() {
        try (InputStream in=ui.getAssets().open("notices/AGPL-3.0.txt")) {
            ByteArrayOutputStream buffer=new ByteArrayOutputStream();
            byte[] chunk=new byte[4096];
            for (int n; (n=in.read(chunk))!=-1;) buffer.write(chunk,0,n);
            TextView license=ui.label(new String(buffer.toByteArray(),StandardCharsets.UTF_8),14,ui.INK,false);
            license.setTextIsSelectable(true);
            ui.pad(license,20,12);
            ScrollView scroller=new ScrollView(ui);
            scroller.setBackgroundColor(ui.PAPER);
            scroller.addView(license);
            new AlertDialog.Builder(ui).setTitle("GNU AGPL · версия 3").setView(scroller)
                    .setPositiveButton("Закрыть",null).show();
        } catch (Exception unavailable) {
            open(ReleaseFeed.REPO+"/blob/v"+UpdateJob.current(app)+"/LICENSE");
        }
    }

    private void check() {
        if (busy) return;
        busy=true;
        progress="Проверяю версию на GitHub…";
        draw();
        worker.execute(()->{
            String result;
            try {
                ReleaseFeed update=UpdateJob.check(app,false);
                result=update==null ? "Установлена актуальная версия" : "Доступна версия "+update.version;
            } catch (Exception error) { result="Не удалось проверить обновление. Повторите позже."; }
            String text=result;
            ui.runOnUiThread(()->{
                busy=false;
                if (visible()) { draw(); notice(text); }
            });
        });
    }

    private void offer() {
        ReleaseFeed update=UpdateJob.available(app);
        if (busy || update==null) return;
        boolean ready=UpdateJob.ready(app,update);
        new AlertDialog.Builder(ui).setTitle(name(update))
            .setMessage((ready?"Обновление загружено.":"Размер загрузки с GitHub — "+size(update)+".")+
                " Перед установкой сохраните открытые письма. Android попросит подтвердить обновление."+changes(update))
            .setNegativeButton("Позже",null)
            .setPositiveButton(ready?"Установить":"Загрузить и установить",(dialog,which)->startInstall(update)).show();
    }

    private void startInstall(ReleaseFeed update) {
        if (busy) return;
        busy=true;
        progress="Подготовка и проверка APK…";
        draw();
        worker.execute(()->{
            boolean ok;
            try { UpdateJob.prepare(app,update); ok=true; }
            catch (Exception failed) { ok=false; }
            boolean verified=ok;
            ui.runOnUiThread(()->{
                busy=false;
                if (!visible()) return;
                draw();
                if (!verified) { notice("Не удалось получить или проверить APK. Установка отменена."); return; }
                if (!canInstall()) {
                    new AlertDialog.Builder(ui).setTitle("Разрешение Android")
                        .setMessage("Для обновления из приложения Android требует разрешить установку из этого источника. Можно скачать APK вручную со страницы выпуска.")
                        .setNegativeButton("Отмена",null)
                        .setNeutralButton("GitHub",(d,i)->open(ReleaseFeed.REPO+"/releases/tag/v"+update.version))
                        .setPositiveButton("Настройки",(dialog,which)->{
                            permissionPending=update;
                            try {
                                ui.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                    Uri.parse("package:"+app.getPackageName())));
                            } catch (RuntimeException blocked) {
                                permissionPending=null;
                                notice("Изменить разрешение на этом устройстве нельзя");
                            }
                        }).show();
                } else install(update);
            });
        });
    }

    private boolean canInstall() {
        try { return app.getPackageManager().canRequestPackageInstalls(); }
        catch (RuntimeException blocked) { return false; }
    }

    @SuppressWarnings("deprecation")
    private void install(ReleaseFeed update) {
        Intent intent=new Intent(Intent.ACTION_INSTALL_PACKAGE)
                .setDataAndType(UpdateProvider.uri(update),UpdateProvider.APK)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            ResolveInfo system=app.getPackageManager().resolveActivity(intent,
                    PackageManager.MATCH_DEFAULT_ONLY|PackageManager.MATCH_SYSTEM_ONLY);
            if (system==null || system.activityInfo==null) throw new IllegalStateException();
            intent.setClassName(system.activityInfo.packageName,system.activityInfo.name);
            ui.startActivity(intent);
        } catch (RuntimeException blocked) {
            notice("Системный установщик недоступен. Открываю страницу выпуска.");
            open(ReleaseFeed.REPO+"/releases/tag/v"+update.version);
        }
    }
}
