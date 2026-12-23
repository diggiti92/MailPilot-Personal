package ru.mailpilot.personal;

import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.OpenableColumns;
import android.text.Editable;
import android.text.InputType;
import android.text.TextUtils;
import android.text.TextWatcher;
import android.text.method.PasswordTransformationMethod;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;
import android.text.util.Rfc822Token;
import android.text.util.Rfc822Tokenizer;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

public final class MainActivity extends MailLayout {
    private static final String HOME="home", REGISTER="registry", CALENDAR="calendar";
    private static final int EXPORT=86;
    private static final String MAIL = "mail", TASKS = "tasks", READ = "read", SETTINGS = "settings";
    private static final String COMPOSE = "compose", DRAFTS = "drafts", INBOX = "INBOX";
    private static final int PICK_DOCUMENT = 61;
    private static final long FOREGROUND_INTERVAL = 5 * 60 * 1000L;
    private static final int EMAIL_TYPE = InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS;
    private static final String[] FILTERS = {"Все", "Непрочитанные", "На проверку", "Приглашения", "Новые", "К работе", "С файлами"};
    private boolean newest=true;
    private final LinkedHashSet<String> selectedLetters=new LinkedHashSet<>();
    private TextView selectionButton;
    private String listSince="";
    private long listStart=0;
    private String positionScope="";
    private int firstVisible=0, firstTop=0;
    private static final ZoneId MSK = ZoneId.of("Europe/Moscow");
    private static final DateTimeFormatter STAMP = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm").withZone(MSK);
    private static final DateTimeFormatter SHORT_STAMP = DateTimeFormatter.ofPattern("dd.MM HH:mm").withZone(MSK);
    private TaskBoard board;
    private RegisterView register;
    private LocalDate calendarDay=LocalDate.now(MSK);
    private String sent="Sent",previousPage="",accountKey="",sound="soft";
    private boolean autoSync=true;
    private CheckBox autoChoice;
    private TextView soundButton;
    private RegistryData index;
    private List<RegistryData.Row> exportRows;
    private final ExecutorService indexing=Executors.newSingleThreadExecutor();
    private volatile int generation;
    private boolean resumed, csvExport;
    private int requested=-1;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private MobileStore store;
    private UpdatePanel releases;
    private String screen = HOME, folder = INBOX, readerSource = MAIL, composeSource = MAIL, query = "", activeId = "";
    private int filter = 0, readerTab = 0;
    private boolean busy = false, receiverActive = false, sending = false;
    private final Handler refreshClock = new Handler(Looper.getMainLooper());
    private final Runnable refreshWhenDue = this::checkForegroundSync;
    private static final long TASK_INTERVAL = 60_000L;
    private final Runnable checkTasks = () -> exchangeTasks(false);
    private boolean exchangingTasks, tasksPending;
    private LinearLayout taskLinkCard;
    private long retryAfter;
    private boolean foreground, automaticRefreshFailed;
    private int operation = 0;
    private Runnable removeBackHandler;
    private JSONArray records = new JSONArray(), localDrafts = new JSONArray();
    private JSONObject draft;
    private EditText toField, ccField, subjectField, bodyField;
    private EditText accountField, passwordField;
    private CheckBox notificationChoice;
    private LinearLayout progressBar;
    private TextView progressText, emptyText;
    private TextView retryNotice;
    private MailAdapter adapter;
    private final BroadcastReceiver updates = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if(!busy && !exchangingTasks) updateVisible();
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        choosePalette(getSharedPreferences("appearance",0).getString("palette","sage"));
        store = new MobileStore(this);
        releases = new UpdatePanel(this);
        UpdateJob.schedule(this);
        board = new TaskBoard(this,store,this::openLetter,this::boardChanged);
        register = new RegisterView(this,this::openLetter);
        if (state != null) {
            screen = state.getString("screen", MAIL);
            folder = state.getString("folder", INBOX);
            activeId = state.getString("activeId", "");
            readerSource = state.getString("readerSource", MAIL);
            composeSource = state.getString("composeSource", MAIL);
            query = state.getString("query", "");
            newest=state.getBoolean("newest",true);
            setListStart(state.getString("fromDate",""));
            filter = state.getInt("filter");
            readerTab = state.getInt("readerTab");
            calendarDay=LocalDate.parse(state.getString("calendar",calendarDay.toString()));
            register.restore(state);
        }
        reload();
        Object previous=getLastNonConfigurationInstance();
        if(previous instanceof PendingExport){
            PendingExport job=(PendingExport)previous;
            if(job.account.equals(accountKey)){exportRows=job.rows;csvExport=job.csv;}
        }
        if (COMPOSE.equals(screen) && state != null) {
            draft = find(localDrafts, state.getString("draftId"));
            if (draft == null) screen = MAIL;
        }
        if (!store.connected()) screen = SETTINGS;
        if (state == null && store.connected()) consumeNotification(getIntent());
        if (store.connected() && autoSync) MailJob.schedule(this);
        render();
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (sending || !store.connected() || !NotificationLink.valid(this, intent)) return;
        setIntent(intent);
        if (COMPOSE.equals(screen) && draft != null) {
            captureDraft();
            try { store.saveDraft(draft); } catch (Exception e) { showError(e); return; }
        }
        reload();
        consumeNotification(intent);
        render();
    }

    private void consumeNotification(Intent intent) {
        if (!NotificationLink.valid(this, intent)) return;
        String target = intent.getStringExtra("id");
        NotificationLink.consume(intent);
        if (find(records, target) != null) {
            activeId = target;
            opened = cachedLetter(target);
            readerSource = MAIL;
            readerTab = 0;
            screen = READ;
            markSeenOnOpen(activeId);
        }
    }

    @Override protected void onResume() {
        super.onResume();
        releases.resume();
        foreground = true;
        IntentFilter events = new IntentFilter("ru.mailpilot.personal.MAIL_UPDATED");
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(updates, events, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(updates, events);
        receiverActive = true;
        if(resumed && !busy)updateVisible();
        resumed=true;
        scheduleCheck();
        scheduleTasks();
    }

    @Override protected void onPause() {
        releases.pause();
        foreground = false;
        refreshClock.removeCallbacks(refreshWhenDue);
        refreshClock.removeCallbacks(checkTasks);
        if (receiverActive) { unregisterReceiver(updates); receiverActive = false; }
        super.onPause();
    }

    @Override protected void onDestroy() {
        if (removeBackHandler != null) removeBackHandler.run();
        refreshClock.removeCallbacks(checkTasks);
        stopPreview();
        indexing.shutdownNow();
        releases.close();
        worker.shutdown();
        super.onDestroy();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putString("screen", screen); state.putString("folder", folder);
        state.putString("activeId", activeId); state.putString("readerSource", readerSource);
        state.putString("composeSource", composeSource); state.putString("query", query);
        state.putInt("filter", filter); state.putInt("readerTab", readerTab);
        state.putString("calendar",calendarDay.toString());
        state.putString("fromDate",listSince);state.putBoolean("newest",newest);
        register.save(state);
        if (COMPOSE.equals(screen) && draft != null && !sending) {
            captureDraft();
            try { store.saveDraft(draft); state.putString("draftId", draft.optString("id")); }
            catch (Exception e) { showError(e); }
        }
    }

    private void updateVisible() {
        if (store==null) return;
        reload();
        if(SETTINGS.equals(screen)) { drawTaskLink();return; }
        if(COMPOSE.equals(screen))return;
        if (adapter!=null) {adapter.apply();if(MAIL.equals(screen))requestIndex();}
        else if(TASKS.equals(screen)) board.refresh(records);
        else if(READ.equals(screen)) {opened=cachedLetter(activeId);render();}
        else render();
    }

    private void reload() {
        try {
            JSONObject cfg=store.settings();
            String key=cfg.optString("account");
            if (!accountKey.isEmpty() && !accountKey.equals(key)) {
                register.reset(); exportRows=null; query="";folder=INBOX; filter=0;
                opened=null;draft=null;pendingOpen=activeId="";index=null;setListStart("");positionScope="";
            }
            accountKey=key;
            sent=cfg.optString("sentFolder","Sent");
            autoSync=cfg.optBoolean("autoSync",true);
            records = store.letters();
            localDrafts = store.drafts();
            generation++;index=null;
        } catch (Exception e) { showError(e); }
    }

    private void requestIndex() {
        if(index!=null || requested==generation || isDestroyed())return;
        int token=generation;requested=token;
        JSONArray snapshot=records;
        String outgoing=sent;
        indexing.execute(()->{
            if(token!=generation || Thread.currentThread().isInterrupted())return;
            try {
                RegistryData next=RegistryData.build(snapshot,outgoing);
                runOnUiThread(()->{
                    if(token!=generation || isFinishing() || isDestroyed())return;
                    index=next;
                    if(REGISTER.equals(screen))render();
                    else if(MAIL.equals(screen) && adapter!=null)adapter.apply();
                    else if(READ.equals(screen) && readerTab==0 && !busy)render();
                });
            }catch(RuntimeException error){
                runOnUiThread(()->{
                    if(token!=generation || isDestroyed() || isFinishing())return;
                    requested=-1;
                    if(REGISTER.equals(screen)){
                        panel.removeAllViews();
                        panel.addView(button("Повторить сборку реестра",TEAL,PAPER,this::render));
                        showError(error);
                    }
                });
            }
        });
    }

    private void showDay() {
        boolean calendar=CALENDAR.equals(screen);
        header(calendar?"Календарь":"Обзор дня",calendar,calendar?"Сегодня":"Обновить",
            calendar?()->openCalendar(LocalDate.now(MSK)):()->refresh(false));
        if(!calendar) {
            releases.banner();
            toolbar.addView(actionIcon(dark?R.drawable.ic_sun:R.drawable.ic_moon,"Дневная или тёмная тема",0xffffffff,()->{
                savePalette(dark?getSharedPreferences("appearance",0).getString("day","sage"):"graphite");render();
            }));
            toolbar.addView(actionIcon(R.drawable.ic_new,"Написать",0xffffffff,()->beginCompose(null,"")));
        }
        DayView view=new DayView(this,records,TaskBoard.items(this,store,records),board,sent,
            this::openLetter,()->showInbox(0),()->showTasks(0),()->go(HOME),this::openCalendar,this::showInbox,this::showTasks);
        if(calendar)view.calendar(calendarDay);else view.show();
        navigation();
    }

    private void openCalendar(LocalDate day){calendarDay=day;screen=CALENDAR;render();}
    private void showInbox(int mode){query="";folder=INBOX;filter=mode;setListStart("");go(MAIL);}
    private void showTasks(int mode){board.focus(mode);go(TASKS);}
    private void openRegistry(){
        header("Реестр",false,null,null);
        toolbar.addView(actionIcon(R.drawable.ic_sync,"Обновить почту",0xffffffff,()->refresh(false)));
        register.displayControl();
        toolbar.addView(actionIcon(R.drawable.ic_export,"Экспорт в Excel",0xffffffff,this::pickExcel));
        if(index==null){
            TextView waiting=label("Собираю историю комплектов…",15,MUTED,false);
            waiting.setGravity(Gravity.CENTER);grow(panel,waiting);requestIndex();
        }else register.show(index);
        navigation();
    }

    private static final class PendingExport {
        final List<RegistryData.Row> rows;
        final boolean csv;
        final String account;
        PendingExport(List<RegistryData.Row> rows,boolean csv,String account){this.rows=rows;this.csv=csv;this.account=account;}
    }
    @Override public Object onRetainNonConfigurationInstance(){
        return exportRows==null?null:new PendingExport(exportRows,csvExport,accountKey);
    }
    private void pickExcel(){
        if(busy || index==null){toast("Дождитесь обновления реестра");return;}
        List<RegistryData.Row> rows=register.selection();
        if(rows.isEmpty()){toast("Нет писем для экспорта");return;}
        new AlertDialog.Builder(this).setTitle("Выгрузить строки · "+rows.size())
            .setItems(new String[]{"Книга Excel (.xlsx)","Таблица CSV (.csv)"},(d,i)->{
                csvExport=i==1;
                exportRows=rows;
                Intent save=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
                save.setType(csvExport?"text/csv":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
                save.putExtra(Intent.EXTRA_TITLE,"MailPilot-"+LocalDate.now(MSK)+(csvExport?".csv":".xlsx"));
                try {startActivityForResult(save,EXPORT);}catch(RuntimeException e){exportRows=null;showError(e);}
            }).show();
    }
    private void finishExport(int result, Intent data){
        List<RegistryData.Row> rows=exportRows;exportRows=null;
        if(result!=RESULT_OK || data==null)return;
        Uri uri=data.getData();
        if(rows==null || uri==null || !"content".equals(uri.getScheme())){
            toast("Выберите выгрузку из реестра ещё раз");return;
        }
        boolean csv=csvExport;
        run("Выгружаю реестр…",()->{
            try(java.io.OutputStream out=getContentResolver().openOutputStream(uri,"wt")){
                if(out==null)throw new java.io.IOException("Не удалось открыть выбранный файл");
                if(csv)RegistryData.writeCsv(out,rows);else RegistryData.writeExcel(out,rows);
            }
            return rows.size();
        },size->toast("Сохранено строк · "+size));
    }

    private static String ruDate(String iso){
        try{return LocalDate.parse(iso).format(DateTimeFormatter.ofPattern("dd.MM.yyyy"));}
        catch(java.time.DateTimeException ignored){return iso;}
    }

    private void go(String destination) {
        screen = destination;
        // Reuse the current snapshot between sections. Only mail or task changes invalidate it.
        if(DRAFTS.equals(screen) || !store.connected())reload();
        render();
    }

    private void render() {
        if(adapter!=null && adapter.list!=null)adapter.remember();
        adapter = null;
        taskLinkCard=null;
        releases.detach();
        register.detach();
        selectedLetters.clear();selectionButton=null;
        switch (screen) {
            case HOME: case CALENDAR: showDay(); break;
            case REGISTER: openRegistry();break;
            case TASKS:
                header("Задачи",false,"+ Задача",board::create);
                board.show(records);navigation();break;
            case SETTINGS: settings(); break;
            case READ: reader(); break;
            case COMPOSE: composer(); break;
            default: listScreen(); break;
        }
        if(!previousPage.equals(screen))appear(panel);
        previousPage=screen;
        backHandler();
        scheduleCheck();
    }
    private void backHandler(){
        if (Build.VERSION.SDK_INT >= 33) {
            boolean nested = READ.equals(screen) || COMPOSE.equals(screen) || DRAFTS.equals(screen)
                    || REGISTER.equals(screen) || CALENDAR.equals(screen) || HOME.equals(screen) || TASKS.equals(screen) || (SETTINGS.equals(screen) && store.connected())
                    || MAIL.equals(screen) && !selectedLetters.isEmpty();
            if (nested && removeBackHandler == null) removeBackHandler = BackNavigation.register(this);
            if (!nested && removeBackHandler != null) { removeBackHandler.run(); removeBackHandler = null; }
        }
    }

    private boolean visibleMailbox() {
        return foreground && exportRows==null && autoSync && store.connected() && (HOME.equals(screen) || CALENDAR.equals(screen)
            || MAIL.equals(screen) || TASKS.equals(screen) || REGISTER.equals(screen));
    }

    private void boardChanged() {
        updateVisible();
        pushTasks();
    }

    private void pushTasks() {
        if (!store.taskSyncEnabled()) return;
        // A drop is already durable. Queue delivery even if the user backgrounds the app now.
        tasksPending=true;
        exchangeTasks(false);
    }

    private void scheduleTasks() {
        refreshClock.removeCallbacks(checkTasks);
        if (!foreground || exchangingTasks || !store.taskSyncEnabled()) return;
        long delay=TASK_INTERVAL;
        try {
            long age=System.currentTimeMillis()-store.settings().optLong("lastTaskSync");
            if(age>=0)delay=Math.max(0,TASK_INTERVAL-age);
        } catch(Exception ignored) {}
        refreshClock.postDelayed(checkTasks,delay);
    }

    private void exchangeTasks(boolean manual) {
        if (exchangingTasks || !store.taskSyncEnabled() || isDestroyed() || isFinishing()) return;
        refreshClock.removeCallbacks(checkTasks);
        if (!manual && !tasksPending && !foreground) return;
        if (busy && !tasksPending) {
            if(manual)toast("Дождитесь окончания обновления почты");
            if(foreground)refreshClock.postDelayed(checkTasks,5000);
            return;
        }
        exchangingTasks=true;
        tasksPending=false;
        drawTaskLink();
        String owner=store.account();
        worker.execute(()->{
            MobileStore.TaskUpdate result=null;
            try { result=store.syncTasksFor(owner); }
            catch(Exception ignored) { /* Local changes remain queued until the next successful exchange. */ }
            final MobileStore.TaskUpdate update=result;
            runOnUiThread(()->{
                if(isDestroyed() || isFinishing())return;
                exchangingTasks=false;
                if (owner.equals(store.account()) && store.taskSyncEnabled()) {
                    if(update!=null && update.received) updateVisible();
                    else drawTaskLink();
                    if(manual)toast(update!=null?update.message:"Обмен отложен. Изменения сохранены на телефоне.");
                }
                if(tasksPending)exchangeTasks(false);
                else if(foreground && store.taskSyncEnabled())refreshClock.postDelayed(checkTasks,TASK_INTERVAL);
            });
        });
    }

    private void scheduleCheck() {
        refreshClock.removeCallbacks(refreshWhenDue);
        if (visibleMailbox()) refreshClock.post(refreshWhenDue);
    }

    private void checkForegroundSync() {
        if (!visibleMailbox()) return;
        if (busy) { refreshClock.postDelayed(refreshWhenDue, 30000); return; }
        long last;
        try { last = store.settings().optLong("lastSync"); }
        catch (Exception e) { refreshClock.postDelayed(refreshWhenDue, FOREGROUND_INTERVAL); return; }
        long age = System.currentTimeMillis() - last;
        long delay = last > 0 && age >= 0 ? Math.max(0, FOREGROUND_INTERVAL - age) : 0;
        delay = Math.max(delay, retryAfter - SystemClock.elapsedRealtime());
        if (delay > 0) refreshClock.postDelayed(refreshWhenDue, delay);
        else refresh(false, true);
    }

    private static final class BackNavigation {
        static Runnable register(MainActivity activity) {
            android.window.OnBackInvokedCallback back = activity::onBackPressed;
            android.window.OnBackInvokedDispatcher dispatcher = activity.getOnBackInvokedDispatcher();
            dispatcher.registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, back);
            return () -> dispatcher.unregisterOnBackInvokedCallback(back);
        }
    }

    private void header(String title, boolean back, String actionName, Runnable action) {
        shell(title, back, actionName, action);
        progressBar = row();
        progressBar.setBackgroundColor(LIGHT_TEAL);
        pad(progressBar, 12, 3);
        progressBar.addView(new ProgressBar(this), dp(22), dp(22));
        gap(progressBar, 8);
        progressText = label(busy ? progressMessage : "", 14, INK, false);
        grow(progressBar, progressText);
        panel.addView(progressBar);
        progressBar.setVisibility(busy ? View.VISIBLE : View.GONE);
        retryNotice = button("Не удалось обновить почту · Повторить", 0xff795211, 0xffffedd0, () -> refresh(false));
        panel.addView(retryNotice);
        updateRetryNotice();
    }

    private void updateRetryNotice() {
        if (retryNotice != null) retryNotice.setVisibility(automaticRefreshFailed && !busy
                && !SETTINGS.equals(screen) && !COMPOSE.equals(screen) ? View.VISIBLE : View.GONE);
    }

    private void navigation() {
        divider(root);root.addView(nav,FILL,WRAP);
        navItem("День",HOME,R.drawable.ic_day,HOME.equals(screen)||CALENDAR.equals(screen));
        navItem("Почта",MAIL,R.drawable.ic_mail,MAIL.equals(screen)||DRAFTS.equals(screen));
        navItem("Задачи",TASKS,R.drawable.ic_tasks,TASKS.equals(screen));
        navItem("Реестр",REGISTER,R.drawable.ic_table,REGISTER.equals(screen));
        navItem("Ещё",SETTINGS,R.drawable.ic_options,SETTINGS.equals(screen));
        pad(nav,4,4);
    }
    private void navItem(String name,String destination,int icon,boolean selected){
        int color=selected?TEAL:MUTED;
        TextView item=button(name,color,selected?LIGHT_TEAL:PAPER,()->{
            if(!store.connected() && !SETTINGS.equals(destination)){toast("Сначала подключите ящик");return;}
            if(MAIL.equals(destination) && MAIL.equals(screen)){chooseFolder();return;}
            if(REGISTER.equals(destination) && REGISTER.equals(screen)){register.reset();render();return;}
            go(destination);
        });
        pad(item,1,6);item.setTextSize(12); item.setSingleLine(true);item.setMinHeight(dp(54));
        item.setAutoSizeTextTypeUniformWithConfiguration(9,12,1,2);
        item.setCompoundDrawables(null,icon(icon,color,22),null,null);item.setCompoundDrawablePadding(dp(4));
        item.setSelected(selected);grow(nav,item);
    }

    private String progressMessage = "";
    private <T> void run(String status, Callable<T> task, Consumer<T> success) {
        run(status, task, success, false);
    }

    private <T> void run(String status, Callable<T> task, Consumer<T> success, boolean quietFailure) {
        if (busy) { toast("Дождитесь завершения текущей операции"); return; }
        busy = true;
        updateRetryNotice();
        int token = ++operation;
        progressMessage = status;
        if (progressBar != null) {
            progressText.setText(status);
            progressBar.setVisibility(View.VISIBLE);
        }
        worker.execute(() -> {
            try {
                T result = task.call();
                runOnUiThread(() -> {
                    if (isDestroyed() || isFinishing() || token != operation) return;
                    busy = false;
                    sending = false;
                    progressBar.setVisibility(View.GONE);
                    try { success.accept(result); } catch (Exception e) { showError(e); }
                    handlePendingOpen();
                    updateRetryNotice();
                    scheduleCheck();
                });
            } catch (Exception e) {
                runOnUiThread(() -> {
                    if (isDestroyed() || isFinishing() || token != operation) return;
                    busy = false;
                    sending = false;
                    progressBar.setVisibility(View.GONE);
                    reload();
                    if (READ.equals(screen)) {
                        opened = cachedLetter(activeId);
                        if (opened == null) go(readerSource); else render();
                    } else if (adapter != null) {adapter.apply();if(MAIL.equals(screen))requestIndex();}
                    else if(REGISTER.equals(screen) || HOME.equals(screen) || TASKS.equals(screen) || CALENDAR.equals(screen))render();
                    if (quietFailure) automaticRefreshFailed = true; else showError(e);
                    updateRetryNotice();
                    handlePendingOpen();
                    scheduleCheck();
                });
            }
        });
    }

    private void refresh(boolean older) {
        refresh(older, false);
    }

    private void refresh(boolean older, boolean automatic) {
        String selected = folder;
        boolean refreshSelected = MAIL.equals(screen) && !INBOX.equalsIgnoreCase(selected);
        if (!older) retryAfter = SystemClock.elapsedRealtime() + FOREGROUND_INTERVAL;
        run(older ? "Загружаю более ранние письма…" : "Обновляю почту…", () -> {
            if (older) store.loadOlder(selected);
            else {
                store.sync();
                if (refreshSelected) store.refreshFolder(selected);
            }
            return null;
        }, ignored -> {
            automaticRefreshFailed = false;
            updateVisible();
            if (!automatic) toast("Почта обновлена");
        }, automatic);
    }

    private void listScreen() {
        boolean drafts=DRAFTS.equals(screen);
        header(drafts?"Черновики":folderName(folder),drafts,null,null);
        if(!drafts){
            toolbar.removeViewAt(0);
            toolbar.addView(actionIcon(R.drawable.ic_menu,"Папки Mail.ru",0xffffffff,this::chooseFolder),0);
            toolbar.addView(actionIcon(R.drawable.ic_sync,"Обновить почту",0xffffffff,()->refresh(false)));
        }
        TextView write=button("Написать",NAVY,BRAND,()->beginCompose(null,""));
        write.setMinHeight(dp(39));toolbar.addView(write);
        if (!drafts) {
            LinearLayout searchBar=row();pad(searchBar,12,7);panel.addView(searchBar);
            EditText search=input("Тема, отправитель или текст",query,InputType.TYPE_CLASS_TEXT,false);
            search.setTextSize(15);search.setMinHeight(dp(44));
            search.setContentDescription("Поиск по теме, отправителю или тексту");
            search.setCompoundDrawables(icon(R.drawable.ic_search,MUTED,18),null,null,null);
            search.setCompoundDrawablePadding(dp(7));grow(searchBar,search);
            TextView order=button(newest?"↓":"↑",TEAL,CANVAS,()->{newest=!newest;render();});
            order.setContentDescription(newest?"Сначала новые. Изменить порядок":"Сначала старые. Изменить порядок");
            order.setTextSize(23);searchBar.addView(order);
            LinearLayout chips=strip(panel);pad(chips,12,4);
            for(int j:new int[]{0,5,1,2,3,4,6}){
                final int k=j;
                TextView chip=chip(FILTERS[k],k==filter,()->{filter=k;render();});
                chips.addView(chip);gap(chips,6);
                if(k==filter)chip.post(()->{if(chip.isAttachedToWindow())
                    chip.requestRectangleOnScreen(new android.graphics.Rect(0,0,chip.getWidth(),chip.getHeight()),true);});
            }
            chips.addView(chip(listSince.isEmpty()?"Период ▾":"С "+ruDate(listSince)+" ▾",!listSince.isEmpty(),this::chooseListStart));
            selectionButton=button("",PRIMARY_TEXT,TEAL,this::selectionMenu);
            selectionButton.setVisibility(View.GONE);panel.addView(selectionButton);
            search.addTextChangedListener(new TextWatcher(){
                public void beforeTextChanged(CharSequence s,int start,int count,int after){}
                public void afterTextChanged(Editable s){}
                public void onTextChanged(CharSequence s,int start,int before,int count){
                    query=s.toString();selectedLetters.clear();
                    if(adapter!=null){adapter.apply();adapter.list.setSelection(0);}
                }
            });
            gap(panel,4);requestIndex();
        }
        ListView list=new ListView(this);
        list.setBackgroundColor(PAPER);list.setDivider(ruleDrawable());list.setDividerHeight(dp(1));
        list.setCacheColorHint(PAPER);
        if(!drafts)list.addFooterView(button("Загрузить более ранние письма",TEAL,PAPER,()->refresh(true)),null,false);
        emptyText=label("",15,MUTED,false);pad(emptyText,14,15);emptyText.setGravity(Gravity.CENTER);panel.addView(emptyText);
        grow(panel,list);adapter=new MailAdapter(list);list.setAdapter(adapter);adapter.apply();
        if(positionScope.equals(adapter.scope))list.setSelectionFromTop(firstVisible,firstTop);
        list.setOnItemClickListener((parent,item,position,id)->{
            if(adapter==null||position>=adapter.getCount())return;
            JSONObject msg=adapter.getItem(position);
            if(drafts){
                try {draft=new JSONObject(msg.toString());}catch(JSONException error){showError(error);return;}
                composeSource=DRAFTS;go(COMPOSE);
            }else if(!selectedLetters.isEmpty())toggleLetter(msg);
            else openLetter(msg);
        });
        if(!drafts)list.setOnItemLongClickListener((parent,item,position,id)->{
            if(adapter==null||position>=adapter.getCount())return false;
            JSONObject msg=adapter.getItem(position);
            toggleLetter(msg);
            return true;
        });
        navigation();
    }

    private void setListStart(String date){
        listSince=date;
        listStart=date.isEmpty()?0:LocalDate.parse(date).atStartOfDay(MSK).toInstant().toEpochMilli();
    }
    private void chooseListStart(){
        LocalDate start=listSince.isEmpty()?LocalDate.now(MSK):LocalDate.parse(listSince);
        DatePickerDialog dialog=new DatePickerDialog(this,(picker,y,m,d)->{
            setListStart(LocalDate.of(y,m+1,d).toString());firstVisible=firstTop=0;render();
        },start.getYear(),start.getMonthValue()-1,start.getDayOfMonth());
        dialog.setTitle("Показать письма с даты");
        dialog.getDatePicker().setMaxDate(System.currentTimeMillis());
        dialog.setButton(DatePickerDialog.BUTTON_NEUTRAL,"Весь период",(d,w)->{setListStart("");render();});
        dialog.show();
    }

    private void toggleLetter(JSONObject msg){
        String id=msg.optString("id");
        if(!selectedLetters.remove(id))selectedLetters.add(id);
        updateSelection();
        adapter.notifyDataSetChanged();
    }
    private void updateSelection(){
        if(selectionButton==null)return;
        selectionButton.setVisibility(selectedLetters.isEmpty()?View.GONE:View.VISIBLE);
        selectionButton.setText("Выбрано · "+selectedLetters.size()+"     Действия ▾");
        backHandler();
    }
    private void clearSelection(){
        selectedLetters.clear();updateSelection();
        if(adapter!=null)adapter.notifyDataSetChanged();
    }
    private void selectionMenu(){
        if(adapter==null)return;
        List<JSONObject> rows=new ArrayList<>();
        for(JSONObject msg:adapter.items)if(selectedLetters.contains(msg.optString("id")))rows.add(msg);
        if(rows.isEmpty()){clearSelection();return;}
        List<String> actions=new ArrayList<>(java.util.Arrays.asList(
            "Пометить прочитанными","Пометить непрочитанными","Переместить в папку","Снять выделение"));
        if(rows.size()==1)actions.add("Открыть письмо");
        new AlertDialog.Builder(this).setTitle("Выбрано писем · "+rows.size())
            .setItems(actions.toArray(new String[0]),(d,i)->{
                if(i==0 || i==1)applySelection(rows,null,i==0);
                if(i==2)chooseDestination(rows.get(0),dest->applySelection(rows,dest,null));
                if(i==3)clearSelection();
                if(i==4){clearSelection();openLetter(rows.get(0));}
            }).show();
    }
    private void applySelection(List<JSONObject> rows,String dest,Boolean seen){
        Runnable apply=()->{
            if(busy){toast("Дождитесь обновления почты");return;}
            clearSelection();
            run("Обновляю письма…",()->store.bulk(rows,dest,seen),count->{
                updateVisible();toast("Обработано писем · "+count);
            });
        };
        if(rows.size()>1 && dest!=null){
            new AlertDialog.Builder(this).setTitle("Переместить писем · "+rows.size())
                .setMessage("Папка в Mail.ru — «"+folderName(dest)+"»")
                .setNegativeButton("Отмена",null).setPositiveButton("Переместить",(d,i)->apply.run()).show();
        }else apply.run();
    }

    private String folderName(String name) {
        if (INBOX.equalsIgnoreCase(name)) return "Входящие";
        if ("Sent".equalsIgnoreCase(name) || "Sent Items".equalsIgnoreCase(name)) return "Отправленные";
        return name;
    }

    private void chooseFolder() {
        LinkedHashSet<String> available = new LinkedHashSet<>();
        available.add(INBOX);
        try {
            JSONArray folders = store.folders();
            for (int i = 0; i < folders.length(); i++) available.add(folders.getString(i));
        } catch (Exception e) { showError(e); return; }
        List<String> choices = new ArrayList<>(available), labels = new ArrayList<>();
        labels.add("Черновики на телефоне");
        for (String item : choices) labels.add(folderName(item));
        new AlertDialog.Builder(this).setTitle("Папки")
                .setItems(labels.toArray(new String[0]), (dialog, which) -> {
                    if (which == 0) { go(DRAFTS); return; }
                    String selected = choices.get(which - 1);
                    folder = selected;
                    query = ""; filter = 0;
                    go(MAIL);
                    if (!busy) run("Обновляю папку…", () -> { store.refreshFolder(selected); return null; }, ignored -> updateVisible());
                }).setNeutralButton("Создать папку", (d, w) -> createFolder()).show();
    }

    private void createFolder() {
        EditText name = input("Название папки", "", InputType.TYPE_CLASS_TEXT, false);
        new AlertDialog.Builder(this).setTitle("Новая папка в Mail.ru").setView(name)
                .setNegativeButton("Отмена", null).setPositiveButton("Создать", (dialog, which) -> {
                    String value = name.getText().toString().trim();
                    if (!value.isEmpty()) run("Создаю папку…", () -> { store.createFolder(value); return null; }, ignored -> toast("Папка создана"));
                }).show();
    }

    private boolean matches(JSONObject msg,RegistryData.Search search) {
        if (!folder.equalsIgnoreCase(msg.optString("folder"))) return false;
        if(listStart>0 && msg.optLong("timestamp")<listStart)return false;
        boolean active=!msg.optBoolean("outgoing") && !"Готово".equals(msg.optString("taskState"));
        switch(filter){
            case 1: if(msg.optBoolean("seen"))return false;break;
            case 2: if(!active||!msg.optBoolean("review"))return false;break;
            case 3: if(!active||!msg.optBoolean("invitation"))return false;break;
            case 4: if(!msg.optBoolean("isNew"))return false;break;
            case 5: if(!active || (msg.optBoolean("seen") && msg.optString("taskState").isEmpty()
                    && !msg.optBoolean("review") && !msg.optBoolean("invitation")))return false;break;
            case 6: if(msg.optJSONArray("parts")==null||msg.optJSONArray("parts").length()==0)return false;break;
            default: break;
        }
        if(index!=null && !query.trim().isEmpty()){
            RegistryData.Row match=index.find(msg.optString("id"));
            if(match!=null)return match.contains(search);
        }
        if (query.trim().isEmpty()) return true;
        String needle = query.trim().toLowerCase(Locale.ROOT);
        for (String key : new String[]{"subject", "contractor", "from", "to", "code", "originalNumber", "project", "summary", "body"})
            if (msg.optString(key).toLowerCase(Locale.ROOT).contains(needle)) return true;
        return false;
    }

    private final class MailAdapter extends BaseAdapter {
        final String scope=screen+folder+filter+newest;
        final ListView list;
        MailAdapter(ListView view){list=view;}
        void remember(){
            if(list.getChildCount()>0){positionScope=scope;firstVisible=list.getFirstVisiblePosition();firstTop=list.getChildAt(0).getTop();}
        }
        final ArrayList<JSONObject> items = new ArrayList<>();
        void apply() {
            items.clear();
            boolean drafts = DRAFTS.equals(screen);
            JSONArray data = drafts ? localDrafts : records;
            RegistryData.Search search=query.trim().isEmpty()?null:new RegistryData.Search(query);
            for (int i = 0; i < data.length(); i++) {
                JSONObject row = data.optJSONObject(i);
                if (row != null && (drafts || matches(row,search))) items.add(row);
            }
            if (!drafts && !newest) java.util.Collections.reverse(items);
            if(!selectedLetters.isEmpty()){
                LinkedHashSet<String> available=new LinkedHashSet<>();
                for(JSONObject msg:items)available.add(msg.optString("id"));
                selectedLetters.retainAll(available);
            }
            updateSelection();
            emptyText.setVisibility(items.isEmpty() ? View.VISIBLE : View.GONE);
            emptyText.setText(drafts ? "Сохранённых черновиков пока нет"
                    : query.trim().isEmpty() && filter == 0 ? "В этой папке пока нет загруженных писем" : "По этому запросу писем не найдено");
            notifyDataSetChanged();
        }
        public int getCount() { return items.size(); }
        public JSONObject getItem(int pos) { return items.get(pos); }
        public long getItemId(int pos) { return pos; }
        public View getView(int pos, View recycled, ViewGroup parent) {
            MailRow row = recycled instanceof MailRow ? (MailRow) recycled : new MailRow();
            row.bind(items.get(pos));
            return row;
        }
    }

    private final class MailRow extends LinearLayout {
        final TextView who, time, subject, preview, badge;
        MailRow() {
            super(MainActivity.this);
            setOrientation(VERTICAL);
            pad(this, 16, 10);
            LinearLayout line = row();
            addView(line);
            who = label("", 14, TEAL, true);
            who.setSingleLine(true); who.setEllipsize(TextUtils.TruncateAt.END);
            grow(line, who);
            gap(line, 6);
            time = badge("",TEAL,LIGHT_TEAL); line.addView(time);gap(this,4);
            subject = label("", 16, INK, false);
            subject.setMaxLines(2); subject.setEllipsize(TextUtils.TruncateAt.END); addView(subject);
            preview = label("", 14, MUTED, false);
            preview.setSingleLine(true); preview.setEllipsize(TextUtils.TruncateAt.END); addView(preview);
            badge = label("", 12, TEAL, true);
            gap(this,5);addView(badge,WRAP,WRAP);pad(badge,7,3);badge.setBackground(shape(LIGHT_TEAL,6));
        }
        void bind(JSONObject msg) {
            boolean drafts = DRAFTS.equals(screen), unread = !drafts && !msg.optBoolean("seen");
            RegistryData.Row r=drafts||index==null?null:index.find(msg.optString("id"));
            boolean sentMail=msg.optBoolean("outgoing")||sent.equalsIgnoreCase(msg.optString("folder"));
            boolean chosen=selectedLetters.contains(msg.optString("id"));
            setBackgroundColor(chosen?LIGHT_TEAL:unread?UNREAD:PAPER);setSelected(chosen);
            who.setText((chosen?"✓  ":unread?"●  ":"")+(drafts||sentMail?first(msg,"to"):r!=null?r.party:first(msg,"contractor","originalSender","from")));
            time.setText(drafts?"":date(msg,true));time.setVisibility(drafts?GONE:VISIBLE);
            subject.setTypeface(Typeface.DEFAULT,unread?Typeface.BOLD:Typeface.NORMAL);
            subject.setText((msg.optBoolean("important")?"★  ":"")+subject(msg));
            String summary=r!=null&&!r.codes.isEmpty()?r.topic:first(msg,"summary","body").replace('\n',' ');
            preview.setText(summary);preview.setVisibility(summary.isEmpty()||summary.equals(subject(msg))?GONE:VISIBLE);
            String project=r==null?msg.optString("project"):r.project;
            String tags=joined(MailRules.NO_PROJECT.equals(project)?"":project,msg.optString("category"),
                    r==null?"":r.code,!msg.optString("dueDate").isEmpty()?"до "+ruDate(msg.optString("dueDate")):"");
            badge.setText(tags);badge.setMaxLines(2);badge.setEllipsize(TextUtils.TruncateAt.END);
            badge.setVisibility(tags.isEmpty()?GONE:VISIBLE);
            setContentDescription(joined(unread ? "Непрочитано" : "", who.getText().toString(), subject(msg), tags, time.getText().toString()));
        }
    }

    private JSONObject opened;
    private String pendingOpen = "";

    private void openLetter(JSONObject msg) {
        if(!READ.equals(screen))readerSource = screen;
        activeId = msg.optString("id");
        opened = cachedLetter(activeId);
        if (opened == null) opened = msg;
        readerTab = 0;
        screen = READ;
        render();
        markSeenOnOpen(activeId);
    }

    private void markSeenOnOpen(String id) {
        if (busy) { pendingOpen = id; return; }
        JSONObject original = find(records, id);
        if (original == null) return;
        run("Открываю письмо…", () -> {
            JSONObject full = store.open(original);
            if (full == null) full = original;
            if (!full.optBoolean("seen")) {
                store.setRead(full, true);
                put(full, "seen", true);
            }
            return full;
        }, full -> {
            reload();
            if (READ.equals(screen) && activeId.equals(id)) { opened = full; render(); }
            else if(REGISTER.equals(screen))render();
            else if(adapter!=null){adapter.apply();requestIndex();}
        });
    }

    private void handlePendingOpen() {
        String pending = pendingOpen;
        pendingOpen = "";
        if (!pending.isEmpty() && READ.equals(screen) && pending.equals(activeId)) markSeenOnOpen(pending);
    }

    private JSONObject current() {
        if (opened != null && activeId.equals(opened.optString("id"))) return opened;
        opened = cachedLetter(activeId);
        return opened;
    }

    private JSONObject cachedLetter(String id) {
        if (id == null || id.isEmpty()) return null;
        try { return store.cached(id); }
        catch (Exception missing) { return find(records, id); }
    }

    private void reader() {
        JSONObject msg = current();
        if (msg == null) { screen = readerSource; render(); return; }
        header("Письмо", true, null, null);
        TextView more = button("Ещё", 0xffffffff, NAVY, () -> {});
        more.setOnClickListener(v -> readerMenu(v, msg));
        toolbar.addView(more);
        LinearLayout form = scrollPanel(), envelope = card(form);
        if(readerTab==0 && !busy)requestIndex();
        RegistryData.Row info=index==null?null:index.find(msg.optString("id"));
        String project=info==null?msg.optString("project"):info.project;
        if(!project.isEmpty() && !MailRules.NO_PROJECT.equals(project)) {
            TextView tag=badge(project,TEAL,LIGHT_TEAL);
            tag.setSingleLine(false);
            envelope.addView(tag,WRAP,WRAP);
            gap(envelope,6);
        }
        TextView title = label((msg.optBoolean("important")?"★  ":"")+subject(msg), 20, INK, true);
        title.setTextIsSelectable(true);
        envelope.addView(title);
        gap(envelope, 7);
        String sender=info==null?first(msg,"contractor","originalSender","from"):info.party;
        envelope.addView(label((msg.optBoolean("outgoing")?"Кому · ":"")+sender, 15, INK, true));
        gap(envelope,5);
        TextView stamp=badge(date(msg, false)+" МСК",TEAL,LIGHT_TEAL);
        stamp.setTextSize(15);envelope.addView(stamp,WRAP,WRAP);
        gap(form, 10);
        LinearLayout tabs = row();
        tabs.setBackground(shape(PAPER, 10));
        form.addView(tabs);
        JSONArray files = array(msg, "parts");
        String[] titles = {"Суть", "Текст", files.length() == 0 ? "Вложения" : "Файлы · " + files.length()};
        for (int i = 0; i < titles.length; i++) {
            final int tab = i;
            TextView item = button(titles[i], i == readerTab ? TEAL : MUTED, i == readerTab ? LIGHT_TEAL : PAPER,
                    () -> { readerTab = tab; render(); });
            item.setSelected(i == readerTab);
            grow(tabs, item);
        }
        gap(form, 8);
        LinearLayout content = card(form);
        if (readerTab == 0) {
            TaskBoard.Item task=taskFor(msg);
            boolean cancelled=task!=null && task.cancelled;
            String summary=first(msg,"summary","subject");
            if(info!=null && (!info.codes.isEmpty() || summary.isEmpty() ||
                summary.matches("(?isu)^(добрый день|здравствуйте|отправлено (из|с) мобильной|коллеги).*")))summary=info.topic;
            if(info!=null && !info.codes.isEmpty()){
                StringBuilder subjectLine=new StringBuilder(info.topic);
                for(String label:info.codes){
                    subjectLine.append("\nШифр ").append(label);
                    String rev=info.revision(label);
                    if(!rev.isEmpty())subjectLine.append(" · ревизия ").append(rev);
                }
                summary=subjectLine.toString();
            }
            detail(content,"О чём письмо",summary);
            if(!msg.optBoolean("outgoing"))
                detail(content,"Что требуется",cancelled?"Встреча отменена":msg.optString("action"));
            if(task!=null && !cancelled){
                if(!task.eventDate.isEmpty())detail(content,task.moved?"Встреча перенесена":"Дата события",joined(ruDate(task.eventDate),task.time));
                if(!task.due.equals(task.eventDate) && !task.done())detail(content,"Срок задачи",ruDate(task.due));
            }
            String number=info==null?msg.optString("originalNumber"):info.number;
            String docDate=info==null?ruDate(msg.optString("originalDate")):info.docDate;
            detail(content,"Исходящее письмо",joined(number,docDate));
            if(info!=null && !info.codes.isEmpty()){
                for(String code:info.codes){
                        int count=index.history(info,code).size();
                        String link=info.codes.size()>1?"История · "+code:"История комплекта";
                        content.addView(button(link+" · "+count+"   →",TEAL,LIGHT_TEAL,()->{
                            register.focus(info.id,code);go(REGISTER);
                        }));
                        gap(content,8);
                }
            }else detail(content,"Комплект РД",joined(msg.optString("code"),
                    msg.optString("revision").isEmpty()?"":"ревизия "+msg.optString("revision")));
            if(task!=null){
                content.addView(button("Стикер · "+(cancelled?"Отменено":task.state),TEAL,PAPER,()->board.open(task)));
                if(!cancelled)content.addView(button(task.done()?"Вернуть в открытые":"Отметить выполненной",TEAL,LIGHT_TEAL,
                        ()->taskState(msg,task.done()?"Открыта":"Готово")));
            }
        } else if (readerTab == 1) {
            detail(content, "От", msg.optString("from"));
            detail(content, "Кому", msg.optString("to"));
            detail(content, "Копия", msg.optString("cc"));
            divider(content); gap(content, 10);
            TextView body = label(msg.optString("body").isEmpty() ? "Текстовая часть письма отсутствует" : msg.optString("body"), 16, INK, false);
            android.text.util.Linkify.addLinks(body, android.text.util.Linkify.WEB_URLS);
            body.setTextIsSelectable(true);
            content.addView(body);
        } else {
            if (files.length() == 0) content.addView(label("Вложений нет", 16, MUTED, false));
            for (int i = 0; i < files.length(); i++) {
                JSONObject part = files.optJSONObject(i);
                if (part == null) continue;
                final int index = i;
                String name = first(part, "name", "type");
                TextView item = button(name + fileSize(part), TEAL, PAPER, () -> openPart(msg, index, part));
                item.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
                content.addView(item);
                if (i + 1 < files.length()) divider(content);
            }
        }
        divider(root);
        LinearLayout actions = row();
        pad(actions, 6, 3);
        actions.setBackgroundColor(PAPER);
        root.addView(actions, FILL, WRAP);
        grow(actions, button("Ответить", PAPER, TEAL, () -> beginCompose(msg, "reply")));
        grow(actions, button("Переслать", TEAL, PAPER, () -> beginCompose(msg, "forward")));
    }

    private void readerMenu(View anchor, JSONObject msg) {
        PopupMenu menu = new PopupMenu(this, anchor);
        menu.getMenu().add("Ответить всем").setOnMenuItemClickListener(item -> { beginCompose(msg, "all"); return true; });
        menu.getMenu().add("Переместить в папку").setOnMenuItemClickListener(item -> { chooseMove(msg); return true; });
        boolean seen = msg.optBoolean("seen");
        menu.getMenu().add(seen ? "Пометить непрочитанным" : "Пометить прочитанным")
                .setOnMenuItemClickListener(item -> {
                    run("Меняю отметку прочтения…", () -> { store.setRead(msg, !seen); return null; },
                            ignored -> { put(msg, "seen", !seen); reload(); if (READ.equals(screen)) render(); });
                    return true;
                });
        TaskBoard.Item task=taskFor(msg);
        if((task==null || !task.cancelled) && !msg.optBoolean("outgoing")){
            if(task==null || task.done())menu.getMenu().add(task!=null?"Вернуть задачу в работу":"Взять в работу")
                .setOnMenuItemClickListener(item->{taskState(msg,"Открыта");return true;});
            if(task!=null)menu.getMenu().add("Изменить срок задачи")
                .setOnMenuItemClickListener(item->{chooseDue(msg);return true;});
        }
        menu.show();
    }

    private TaskBoard.Item taskFor(JSONObject msg){
        if(msg.optBoolean("outgoing"))return null;
        return TaskBoard.find(TaskBoard.items(this,store,records),msg.optString("id"));
    }
    private List<JSONObject> sourcesFor(JSONObject msg){
        TaskBoard.Item group=taskFor(msg);
        return group==null?java.util.Collections.singletonList(msg):group.sources;
    }

    private void chooseDue(JSONObject msg) {
        LocalDate initial;
        try { initial = LocalDate.parse(msg.optString("dueDate")); }
        catch (java.time.format.DateTimeParseException ignored) { initial = LocalDate.now(MSK); }
        DatePickerDialog dialog = new DatePickerDialog(this, (picker, year, month, day) ->
                saveDue(msg, LocalDate.of(year, month + 1, day).toString()),
                initial.getYear(), initial.getMonthValue() - 1, initial.getDayOfMonth());
        dialog.setTitle("Срок задачи");
        dialog.setButton(DatePickerDialog.BUTTON_NEUTRAL, "Автоматически", (d, w) -> saveDue(msg, ""));
        dialog.show();
    }

    private void saveDue(JSONObject msg, String isoDate) {
        List<JSONObject> related=sourcesFor(msg);
        run("Сохраняю срок задачи…", () -> { store.setTasksDue(related, isoDate); return null; }, ignored -> {
            reload();
            if (READ.equals(screen) && activeId.equals(msg.optString("id"))) {
                opened = cachedLetter(activeId); render();
            }
            toast(isoDate.isEmpty() ? "Включён автоматический срок" : "Срок задачи сохранён");
            pushTasks();
        });
    }

    private void chooseMove(JSONObject msg) {
        chooseDestination(msg,target->{
            run("Перемещаю письмо…", () -> { store.move(msg, target); return null; }, ignored -> {
                if(READ.equals(screen) && activeId.equals(msg.optString("id"))){opened=null;screen=readerSource;reload();render();}
                else updateVisible();
                toast("Письмо в папке «" + folderName(target) + "»");
            });
        });
    }
    private void chooseDestination(JSONObject msg,Consumer<String> move) {
        List<String> names = new ArrayList<>(), labels = new ArrayList<>();
        try {
            JSONArray options = store.folders();
            for (int i = 0; i < options.length(); i++) {
                String value = options.getString(i);
                if (!value.equalsIgnoreCase(msg.optString("folder"))) { names.add(value); labels.add(folderName(value)); }
            }
        } catch (Exception e) { showError(e); return; }
        if (names.isEmpty()) { toast("Обновите список папок"); return; }
        new AlertDialog.Builder(this).setTitle("Переместить в папку")
            .setItems(labels.toArray(new String[0]),(dialog,which)->move.accept(names.get(which))).show();
    }

    private void taskState(JSONObject msg, String state) {
        List<JSONObject> related=sourcesFor(msg);
        run("Сохраняю задачу…", () -> { store.setTasks(related, state); return null; }, ignored -> {
            put(msg, "taskState", state); reload(); if (READ.equals(screen)) render();
            toast("Готово".equals(state) ? "Задача выполнена" : "Задача открыта");
            pushTasks();
        });
    }

    private void openPart(JSONObject msg, int index, JSONObject part) {
        run("Открываю вложение…", () -> store.attachment(msg, index), bytes -> {
            try { MobileFiles.open(this, bytes, part.optString("name", "Вложение"), part.optString("type", "application/octet-stream")); }
            catch (Exception e) { showError(e); }
        });
    }

    private void settings() {
        boolean connected = store.connected();
        header(connected ? "Настройки" : "Подключение почты", false, null, null);
        LinearLayout form = scrollPanel();
        JSONObject config;
        try { config = store.settings(); } catch (Exception e) { showError(e); return; }
        sound=config.optString("sound","soft");
        if(connected){
            themeChooser(form);gap(form,12);
            taskLinkCard=card(form);drawTaskLink();gap(form,12);
        }
        LinearLayout account=card(form);
        account.addView(label("Mail.ru и VK WorkSpace", 20, INK, true));
        gap(account, 4);
        account.addView(label("Подключите личный ящик Mail.ru или почту на своём домене в VK WorkSpace.",14,MUTED,false));
        gap(account, 8);
        accountField = input("Адрес электронной почты", config.optString("account"), EMAIL_TYPE, false);
        account.addView(accountField);gap(account,7);
        passwordField = input(connected ? "Новый пароль приложения" : "Пароль приложения", "",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD, false);
        passwordField.setTransformationMethod(PasswordTransformationMethod.getInstance());
        passwordField.setSaveEnabled(false);
        account.addView(passwordField);gap(account,7);
        account.addView(label(connected ? "Оставьте поле пустым, чтобы использовать сохранённый пароль."
                : "Создайте пароль для внешнего приложения в настройках безопасности почты. Обычный пароль от ящика не подходит.", 14, MUTED, false));
        gap(form, 12);
        LinearLayout preferences = card(form);
        preferences.addView(label("Получение почты",18,INK,true));
        autoChoice=check(preferences,"Обновлять почту автоматически",config.optBoolean("autoSync",true));
        preferences.addView(label("В приложении каждые 5 минут. В фоне — примерно раз в 15 минут, Android может отложить проверку.",14,MUTED,false));
        notificationChoice = check(preferences, "Показывать уведомления с содержанием новых писем", config.optBoolean("notify", false));
        soundButton=button(soundCaption(),TEAL,LIGHT_TEAL,this::chooseSound);
        preferences.addView(soundButton);gap(preferences,10);
        long previous = config.optLong("lastSync");
        if (previous > 0) detail(preferences, "Последнее обновление", STAMP.format(Instant.ofEpochMilli(previous)) + " МСК");
        preferences.addView(label("Письма, задачи и реестр хранятся на телефоне. Время указано по Москве.",14,MUTED,false));
        if (connected) {
            gap(preferences,10);
            preferences.addView(button("Правила для новых писем",TEAL,LIGHT_TEAL,()->MailRuleDialog.show(this,store)));
            if(!store.ruleError().isEmpty()) preferences.addView(label(store.ruleError(),13,AMBER,false));
        }
        gap(form, 12);
        form.addView(button(connected ? "Сохранить и обновить" : "Подключить ящик", PRIMARY_TEXT, TEAL, this::saveConnection));
        if(!connected){gap(form,12);themeChooser(form);}
        releases.settings(form);
        if (connected) {
            gap(form, 8);
            form.addView(button("Отключить ящик", dark?0xffffa399:0xff9a352a, PAPER, this::disconnect));
            navigation();
        }
    }

    private void drawTaskLink() {
        LinearLayout box=taskLinkCard;
        if(box==null || !SETTINGS.equals(screen))return;
        JSONObject cfg;
        try {cfg=store.settings();}catch(Exception e){return;}
        box.removeAllViews();
        box.addView(label("Синхронизация задач",18,INK,true));gap(box,6);
        if (!cfg.optBoolean("taskSync")) {
            box.addView(label("Подключите MailPilot Personal на ПК с тем же ящиком. Задачи, сроки и заметки будут обновляться на обоих устройствах.",14,MUTED,false));
            gap(box,10);
            box.addView(button("Подключить ПК",PRIMARY_TEXT,TEAL,this::pairTasks));
            return;
        }
        String error=cfg.optString("taskSyncError");
        long last=cfg.optLong("lastTaskSync");
        box.addView(label(exchangingTasks?"Обновляем задачи…":error.isEmpty()?"Обмен включён":error,
                15,exchangingTasks || error.isEmpty()?TEAL:AMBER,true));
        if(last>0)box.addView(label("Последний обмен · "+STAMP.format(Instant.ofEpochMilli(last))+" МСК",14,MUTED,false));
        gap(box,6);
        box.addView(label("Стикеры отправляются после изменения. Проверяем ПК раз в минуту. В фоне обмен идёт при автоматическом обновлении почты.",14,MUTED,false));
        gap(box,10);
        View sync=button("Синхронизировать",TEAL,LIGHT_TEAL,()->exchangeTasks(true));
        sync.setEnabled(!exchangingTasks);box.addView(sync);
        box.addView(button("Отключить обмен",MUTED,PAPER,()->new AlertDialog.Builder(this)
            .setTitle("Отключить обмен на телефоне?")
            .setMessage("Стикеры останутся на обоих устройствах. Для подключения снова потребуется код с ПК.")
            .setNegativeButton("Отмена",null).setPositiveButton("Отключить",(d,w)->
                run("Отключаю обмен…",()->{store.unpairTasks();return null;},ignored->{
                    tasksPending=false; scheduleTasks();drawTaskLink();
                })).show()));
    }

    private void pairTasks(){
        if(busy){toast("Дождитесь окончания обновления почты");return;}
        String account=store.account();
        LinearLayout body=column();pad(body,22,12);
        body.addView(label("На ПК с тем же ящиком ("+account+") откройте «Настройки» → «Синхронизация задач» → «Подключить телефон».",15,INK,false));
        gap(body,9);
        EditText code=input("Код с ПК · 20 знаков","",InputType.TYPE_CLASS_TEXT |
                InputType.TYPE_TEXT_VARIATION_PASSWORD | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS,false);
        code.setSaveEnabled(false);
        if(Build.VERSION.SDK_INT>=26)code.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        body.addView(code);gap(body,8);
        body.addView(label("Код нужен один раз. В папке _MailPilot_Tasks_Public_v2 хранятся зашифрованные изменения задач и личные стикеры с заметками.",14,MUTED,false));
        android.widget.ScrollView scroll=new android.widget.ScrollView(this);
        scroll.setBackgroundColor(PAPER);scroll.addView(body);
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Подключить ПК").setView(scroll)
                .setNegativeButton("Отмена",null).setPositiveButton("Подключить",null).create();
        dialog.setOnDismissListener(d->code.setText(""));
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String value=code.getText().toString().replaceAll("[\\s-]","");
            if(!value.matches("[A-Za-z2-7]{20}")){code.setError("Введите 20 знаков кода с ПК");return;}
            if(busy || !account.equals(store.account())){toast("Проверьте подключение ящика");return;}
            dialog.dismiss();
            run("Проверяю код с ПК…",()->{store.pairTasks(value);return null;},ignored->{
                updateVisible();scheduleTasks();toast("Синхронизация задач включена");
            });
        });
    }

    private void themeChooser(LinearLayout form){
        LinearLayout colors=card(form);
        colors.addView(label("Оформление",18,INK,true));
        gap(colors,8);
        LinearLayout choices=row();colors.addView(choices);
        int count=0;
        for(PhoneTheme t:PhoneTheme.ALL){
            if(count==3){gap(colors,7);choices=row();colors.addView(choices);}
            if(count%3!=0)gap(choices,7);
            LinearLayout preview=column();
            boolean current=t.key.equals(palette.key);
            android.graphics.drawable.GradientDrawable bg=shape(t.colors[1],11);
            bg.setStroke(dp(current?2:1),current?TEAL:LINE);
            preview.setBackground(bg);pad(preview,8,7);
            LinearLayout sample=row();
            for(int j:new int[]{2,7,3,8}){
                if(sample.getChildCount()>0)gap(sample,3);
                View block=new View(this);block.setBackground(shape(t.colors[j],4));
                sample.addView(block,new LinearLayout.LayoutParams(0,dp(18),1f));
            }
            preview.addView(sample,FILL,WRAP);gap(preview,5);
            TextView caption=line((current?"✓ ":"")+t.label,14,t.colors[4],true);
            caption.setGravity(Gravity.CENTER);caption.setAutoSizeTextTypeUniformWithConfiguration(10,14,1,2);
            preview.addView(caption,FILL,dp(20));
            preview.setOnClickListener(v->{if(!current)applyTheme(t.key);});
            preview.setContentDescription("Тема "+t.label);preview.setSelected(current);
            grow(choices,preview);count++;
        }
    }
    private void applyTheme(String key){
        String address=accountField.getText().toString(),tone=sound;
        Editable password=passwordField.getText();
        boolean sync=autoChoice.isChecked(),notify=notificationChoice.isChecked();
        savePalette(key);render();
        accountField.setText(address);passwordField.setText(password);
        autoChoice.setChecked(sync);notificationChoice.setChecked(notify);
        sound=tone;soundButton.setText(soundCaption());
    }
    private static final String[] SOUNDS={"soft","short","bell","silent"};
    private static final String[] SOUND_NAMES={"Мягкий","Короткий","Колокольчик","Без звука"};
    private int soundIndex(){return Math.max(0,java.util.Arrays.asList(SOUNDS).indexOf(sound));}
    private String soundCaption(){return "Уведомления · "+SOUND_NAMES[soundIndex()];}
    private android.media.MediaPlayer player;
    private void stopPreview(){if(player!=null){player.release();player=null;}}
    private void chooseSound(){
        int[] selected={soundIndex()};
        new AlertDialog.Builder(this).setTitle("Звук нового письма")
            .setSingleChoiceItems(SOUND_NAMES,selected[0],(d,i)->{
                selected[0]=i;stopPreview();
                if(i==3)return;
                try {
                    int[] tones={R.raw.mailpilot_soft,R.raw.mailpilot_short,R.raw.mailpilot_bell};
                    player=android.media.MediaPlayer.create(this,tones[i]);
                    if(player!=null){player.setOnCompletionListener(p->{if(player==p)stopPreview();});player.start();}
                }catch(RuntimeException e){stopPreview();toast("Не удалось воспроизвести звук");}
            }).setNegativeButton("Отмена",null).setPositiveButton("Выбрать",(d,w)->{
                sound=SOUNDS[selected[0]];soundButton.setText(soundCaption());
            }).setOnDismissListener(d->stopPreview()).show();
    }

    private CheckBox check(LinearLayout box, String caption, boolean checked) {
        CheckBox choice = new CheckBox(this);
        choice.setText(caption); choice.setTextSize(15); choice.setTextColor(INK);
        choice.setMinHeight(dp(50)); choice.setChecked(checked); box.addView(choice);
        return choice;
    }

    private void saveConnection() {
        String account = accountField.getText().toString().trim(), secret = passwordField.getText().toString();
        if (!android.util.Patterns.EMAIL_ADDRESS.matcher(account).matches()) { accountField.setError("Введите адрес почты"); return; }
        boolean retained;
        try { retained = store.connected() && account.equalsIgnoreCase(store.settings().optString("account")); }
        catch (Exception e) { showError(e); return; }
        if (secret.isEmpty() && !retained) { passwordField.setError("Введите пароль приложения Mail.ru"); return; }
        if (!retained) {
            AccountDomain.Kind kind = AccountDomain.classify(account);
            if (kind == AccountDomain.Kind.OTHER) {
                accountField.setError("Поддерживаются только ящики Mail.ru и VK WorkSpace");
                accountField.requestFocus();
                return;
            }
            if (kind == AccountDomain.Kind.CUSTOM) {
                new AlertDialog.Builder(this).setTitle("Почта в VK WorkSpace?")
                    .setMessage("Адрес " + account + " относится к вашему домену. Подтвердите, что ящик обслуживается VK WorkSpace. При подключении адрес и пароль приложения будут отправлены на imap.mail.ru.")
                    .setNegativeButton("Отмена", null)
                    .setPositiveButton("Да, подключить", (dialog, which) -> connectMailbox(account, secret))
                    .show();
                return;
            }
        }
        connectMailbox(account, secret);
    }

    private void connectMailbox(String account, String secret) {
        boolean notify = notificationChoice.isChecked();
        boolean sync=autoChoice.isChecked();
        String tone=sound;
        run("Проверяю подключение к Mail.ru…", () -> {
            store.saveSettings(account, secret, notify);
            store.setAutoSync(sync);
            store.setSound(tone);
            store.sync();
            return null;
        }, ignored -> {
            folder = INBOX;if(SETTINGS.equals(screen)){reload();go(HOME);}else updateVisible();
            scheduleTasks();
            toast("Почта обновлена");
            if (notify && Build.VERSION.SDK_INT >= 33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED)
                requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 62);
        });
    }

    private void disconnect() {
        new AlertDialog.Builder(this).setTitle("Отключить ящик на телефоне?")
                .setMessage("Пароль и настройки подключения будут удалены. Письма, задачи и черновики останутся на этом телефоне и снова станут доступны после подключения того же ящика.")
                .setNegativeButton("Отмена", null).setPositiveButton("Отключить", (dialog, which) ->
                    run("Отключаю ящик…", () -> { store.disconnect(); return null; }, ignored -> {
                        activeId = ""; opened = null; draft = null; query = ""; folder = INBOX; go(SETTINGS);scheduleTasks();
                    })).show();
    }

    private void beginCompose(JSONObject original, String mode) {
        composeSource = screen;
        draft = new JSONObject();
        put(draft, "id", UUID.randomUUID().toString());
        JSONArray files = new JSONArray();
        put(draft, "attachments", files);
        if (original != null) {
            boolean forward = "forward".equals(mode);
            String topic = subject(original);
            String lower = topic.toLowerCase(Locale.ROOT);
            if (forward && !lower.startsWith("fwd:") && !lower.startsWith("fw:")) topic = "Fwd: " + topic;
            if (!forward && !lower.startsWith("re:")) topic = "Re: " + topic;
            put(draft, "subject", topic);
            if (!forward) {
                String own;
                try { own = store.settings().optString("account"); } catch (Exception e) { showError(e); return; }
                LinkedHashMap<String,String> primary = new LinkedHashMap<>(), cc = new LinkedHashMap<>();
                collectAddresses(primary, first(original, "replyTo", "from"), own);
                if (primary.isEmpty()) collectAddresses(primary, original.optString("to"), own);
                put(draft, "to", TextUtils.join(", ", primary.values()));
                if ("all".equals(mode)) {
                    collectAddresses(cc, original.optString("to"), own);
                    collectAddresses(cc, original.optString("cc"), own);
                    cc.keySet().removeAll(primary.keySet());
                    put(draft, "cc", TextUtils.join(", ", cc.values()));
                }
                put(draft, "inReplyTo", original.optString("messageId"));
            } else {
                JSONArray parts = array(original, "parts");
                for (int i = 0; i < parts.length(); i++) {
                    JSONObject part = parts.optJSONObject(i);
                    if (part == null) continue;
                    JSONObject file = new JSONObject();
                    put(file, "sourceId", original.optString("id")); put(file, "index", i);
                    put(file, "name", part.optString("name", "Вложение")); put(file, "type", part.optString("type"));
                    files.put(file);
                }
            }
            String quotation = original.optString("body");
            String attribution = joined(date(original, false), original.optString("from"));
            put(draft, "body", forward
                    ? "\n\n---------- Пересланное письмо ----------\nОт: " + original.optString("from") + "\nДата: " + date(original, false) + " МСК\nТема: " + subject(original) + "\n\n" + quotation
                    : "\n\n" + attribution + "\n> " + quotation.replace("\n", "\n> "));
        }
        go(COMPOSE);
    }

    private static void collectAddresses(LinkedHashMap<String,String> result, String header, String own) {
        for (Rfc822Token token : Rfc822Tokenizer.tokenize(header)) {
            String address = token.getAddress();
            if (address == null || address.trim().isEmpty() || own.equalsIgnoreCase(address.trim())) continue;
            result.put(address.trim().toLowerCase(Locale.ROOT), address.trim());
        }
    }

    private void composer() {
        if (draft == null) { screen = MAIL; listScreen(); return; }
        header("Письмо", true, "Отправить", this::sendDraft);
        LinearLayout form = scrollPanel(), fields = card(form);
        toField = input("Кому", draft.optString("to"), EMAIL_TYPE, false);
        ccField = input("Копия", draft.optString("cc"), EMAIL_TYPE, false);
        subjectField = input("Тема", draft.optString("subject"), InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES, false);
        fields.addView(toField); fields.addView(ccField); fields.addView(subjectField);
        gap(form, 8);
        LinearLayout text = card(form);
        bodyField = input("Текст письма", draft.optString("body"),
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES, true);
        bodyField.setMinLines(6);
        bodyField.setGravity(Gravity.TOP | Gravity.START);
        text.addView(bodyField);
        gap(form, 8);
        LinearLayout files = card(form);
        JSONArray attachments = array(draft, "attachments");
        for (int i = 0; i < attachments.length(); i++) {
            JSONObject file = attachments.optJSONObject(i);
            if (file == null) continue;
            int index = i;
            LinearLayout fileRow = row();
            grow(fileRow, label(file.optString("name", "Вложение"), 14, INK, false));
            TextView remove = button("Убрать", MUTED, PAPER, () -> {
                captureDraft();
                array(draft, "attachments").remove(index);
                render();
            });
            remove.setContentDescription("Убрать " + file.optString("name", "вложение"));
            fileRow.addView(remove); files.addView(fileRow);
        }
        files.addView(button("Прикрепить файл", TEAL, LIGHT_TEAL, this::pickFile));
        gap(form, 8);
        form.addView(button("Сохранить в черновиках", TEAL, PAPER, this::saveDraft));
    }

    private void captureDraft() {
        if (draft == null || toField == null || !COMPOSE.equals(screen)) return;
        put(draft, "to", toField.getText().toString().trim()); put(draft, "cc", ccField.getText().toString().trim());
        put(draft, "subject", subjectField.getText().toString()); put(draft, "body", bodyField.getText().toString());
    }

    private void pickFile() {
        captureDraft();
        Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        pick.addCategory(Intent.CATEGORY_OPENABLE);
        pick.setType("*/*");
        pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        pick.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        try { startActivityForResult(pick, PICK_DOCUMENT); } catch (Exception e) { showError(e); }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if(request==EXPORT){finishExport(result,data);return;}
        if (request != PICK_DOCUMENT || result != RESULT_OK || data == null || draft == null) return;
        LinkedHashSet<Uri> uris = new LinkedHashSet<>();
        if (data.getData() != null) uris.add(data.getData());
        if (data.getClipData() != null) {
            for (int i = 0; i < data.getClipData().getItemCount(); i++) {
                Uri selected = data.getClipData().getItemAt(i).getUri();
                if (selected != null) uris.add(selected);
            }
        }
        captureDraft();
        for (Uri uri : uris) {
            if (!"content".equals(uri.getScheme())) continue;
            try { getContentResolver().takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION); }
            catch (SecurityException ignored) { /* Provider may grant access only for the current session. */ }
            String name = uri.getLastPathSegment();
            try (Cursor cursor = getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
                if (cursor != null && cursor.moveToFirst() && cursor.getColumnCount() > 0) name = cursor.getString(0);
            } catch (RuntimeException e) { showError(e); continue; }
            JSONObject file = new JSONObject();
            put(file, "uri", uri.toString()); put(file, "name", name == null ? "Вложение" : name);
            put(file, "type", getContentResolver().getType(uri));
            array(draft, "attachments").put(file);
        }
        render();
    }

    private void saveDraft() {
        if (busy) { toast("Дождитесь завершения текущей операции"); return; }
        captureDraft();
        try { store.saveDraft(draft); } catch (Exception e) { showError(e); return; }
        draft = null;
        go(DRAFTS); toast("Черновик сохранён на телефоне");
    }

    private void sendDraft() {
        if (busy) { toast("Дождитесь завершения текущей операции"); return; }
        captureDraft();
        String recipients = draft.optString("to");
        if (recipients.isEmpty()) { toField.setError("Укажите получателя"); return; }
        if (!validAddresses(recipients)) { toField.setError("Проверьте адреса получателей"); return; }
        if (!draft.optString("cc").isEmpty() && !validAddresses(draft.optString("cc"))) { ccField.setError("Проверьте адреса в копии"); return; }
        final JSONObject outgoing;
        try { outgoing = new JSONObject(draft.toString()); } catch (JSONException e) { showError(e); return; }
        sending = true;
        run("Отправляю письмо…", () -> {
            store.saveDraft(outgoing);
            try { store.send(outgoing); return ""; }
            catch (MailServer.DeliveredException delivered) { return delivered.getLocalizedMessage(); }
        }, deliveryWarning -> {
            draft = null; reload(); go(MAIL);
            if (deliveryWarning.isEmpty()) toast("Письмо отправлено");
            else new AlertDialog.Builder(this).setTitle("Письмо отправлено").setMessage(deliveryWarning).setPositiveButton("Закрыть", null).show();
        });
    }

    private boolean validAddresses(String header) {
        Rfc822Token[] tokens = Rfc822Tokenizer.tokenize(header);
        if (tokens.length == 0) return false;
        for (Rfc822Token token : tokens)
            if (token.getAddress() == null || !android.util.Patterns.EMAIL_ADDRESS.matcher(token.getAddress()).matches()) return false;
        return true;
    }

    @Override public void onBackPressed() {
        if(!selectedLetters.isEmpty()){clearSelection();return;}
        if (COMPOSE.equals(screen) && draft != null) {
            if (busy) { toast("Дождитесь завершения текущей операции"); return; }
            captureDraft();
            new AlertDialog.Builder(this).setTitle("Закрыть письмо?")
                    .setPositiveButton("В черновики", (d, w) -> saveDraft())
                    .setNegativeButton("Продолжить", null)
                    .setNeutralButton("Удалить", (d, w) -> {
                        try { store.deleteDraft(draft.optString("id")); } catch (Exception e) { showError(e); return; }
                        draft = null; go(composeSource);
                    }).show();
        } else if (READ.equals(screen)) { opened = null; go(readerSource); }
        else if (REGISTER.equals(screen) && register.closeHistory()) return;
        else if (CALENDAR.equals(screen)) go(HOME);
        else if (DRAFTS.equals(screen) || REGISTER.equals(screen) || CALENDAR.equals(screen) || HOME.equals(screen) || TASKS.equals(screen) || (SETTINGS.equals(screen) && store.connected())) go(MAIL);
        else super.onBackPressed();
    }

    private String date(JSONObject msg, boolean compact) {
        long stamp = msg.optLong("timestamp");
        return stamp > 0 ? (compact ? SHORT_STAMP : STAMP).format(Instant.ofEpochMilli(stamp)) : msg.optString("date");
    }

    private String fileSize(JSONObject part) {
        long size = part.optLong("size");
        if (size <= 0) return "";
        return size >= 1024 * 1024 ? String.format(Locale.getDefault(), "  ·  %.1f МБ", size / 1048576.0) : "  ·  " + ((size + 1023) / 1024) + " КБ";
    }

    private static JSONObject find(JSONArray items, String id) {
        if (id == null || id.isEmpty()) return null;
        for (int i = 0; i < items.length(); i++) {
            JSONObject msg = items.optJSONObject(i);
            if (msg != null && id.equals(msg.optString("id"))) return msg;
        }
        return null;
    }

    private static String first(JSONObject msg, String... keys) {
        for (String key : keys) {
            String value = msg.optString(key);
            if (!value.trim().isEmpty()) return value;
        }
        return "";
    }

    private static String subject(JSONObject msg) {
        String subject = msg.optString("subject");
        return subject.trim().isEmpty() ? "Без темы" : subject;
    }

    private static String joined(String... parts) {
        List<String> tokens = new ArrayList<>();
        for (String part : parts) if (part != null && !part.trim().isEmpty()) tokens.add(part.trim());
        return TextUtils.join("  ·  ", tokens);
    }

    private static JSONArray array(JSONObject object, String key) {
        JSONArray data = object.optJSONArray(key);
        if (data != null) return data;
        data = new JSONArray(); put(object, key, data); return data;
    }

    private static void put(JSONObject object, String key, Object value) {
        try { object.put(key, value); } catch (JSONException e) { throw new IllegalArgumentException(e); }
    }

    private void toast(String text) { Toast.makeText(this, text, Toast.LENGTH_SHORT).show(); }

    private void showError(Exception e) {
        if (isFinishing() || isDestroyed()) return;
        String message = e.getLocalizedMessage();
        new AlertDialog.Builder(this).setTitle("MailPilot")
                .setMessage(message == null || message.trim().isEmpty() ? "Не удалось выполнить операцию" : message)
                .setPositiveButton("Закрыть", null).show();
    }
}
