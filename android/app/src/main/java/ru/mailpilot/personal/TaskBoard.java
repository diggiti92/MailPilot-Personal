package ru.mailpilot.personal;

import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.content.ClipData;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Point;
import android.graphics.Shader;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.GradientDrawable;
import android.os.AsyncTask;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextUtils;
import android.text.TextWatcher;
import android.view.DragEvent;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.Instant;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.function.Consumer;

import static ru.mailpilot.personal.MailLayout.FILL;
import static ru.mailpilot.personal.MailLayout.WRAP;

/** One swipe-free phone lane with persistent drop targets. Tablets show all three lanes. */
final class TaskBoard extends TaskModel {
    private static final String[] FILTER = {"Все задачи","На сегодня","Просроченные","Важные","На проверку",
            "Совещания","Комиссии","Личные","Без срока"};
    private static final int[][] FILLS = {
            {0xfffff1ae,0xffd5ecff,0xffffe0cf,0xffd6f1e4},
            {0xff493d22,0xff233e5d,0xff4e3335,0xff1c413e}};
    private static final int[][] TAPE = {
            {0xffd2a730,0xff548ed5,0xffdb876d,0xff3bad8d},
            {0xffbd9341,0xff719adb,0xffd79182,0xff63b59c}};
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd.MM.yyyy");
    private static final DateTimeFormatter STAMP = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm").withZone(MSK);
    private final MailLayout ui;
    private final MobileStore store;
    private final Consumer<JSONObject> openLetter;
    private final Runnable changed;
    private final int[] scroll = new int[4];
    private List<Item> all = new ArrayList<>();
    private LinearLayout surface;
    private TextView filterButton;
    private EditText search;
    private int selected, filter;
    private String query = "";
    private boolean archive, writing, moving, pending, selectedOnce;
    private String account = "";

    TaskBoard(MailLayout ui, MobileStore store, Consumer<JSONObject> openLetter, Runnable changed) {
        this.ui=ui;
        this.store=store;
        this.openLetter=openLetter;
        this.changed=changed;
    }

    private static String mailbox(MobileStore store) {
        try { return store.settings().optString("account").toLowerCase(Locale.ROOT); }
        catch (JSONException e) { return ""; }
    }

    static List<Item> items(MailLayout ui, MobileStore store, JSONArray records) {
        String sent = "Sent";
        try { sent = store.settings().optString("sentFolder",sent); } catch (JSONException ignored) { }
        List<Item> tasks = fromMail(records,sent);
        for (JSONObject row : TaskReplica.personal(store)) tasks.add(new Item(row,true));
        tasks.sort(ORDER);
        return tasks;
    }

    /** Reset stale search/archive state when navigating from a dashboard metric. */
    void focus(int mode) {
        account=mailbox(store);
        filter=(mode==2 || mode==4) ? mode : 0;
        selected=0;
        archive=selectedOnce=false;
        query="";
        java.util.Arrays.fill(scroll,0);
        if (surface!=null && surface.getParent()==ui.panel) {
            filterButton.setText(FILTER[filter]+" ▾");
            if (search.length()>0) search.setText("");
            else drawBoard();
        }
    }

    void show(JSONArray records) {
        String current = mailbox(store);
        if (!current.equals(account)) {
            selected=filter=0;
            archive=selectedOnce=false;
            query="";
            account=current;
        }
        LinearLayout tools=ui.row();
        ui.pad(tools,10,5);
        ui.panel.addView(tools,FILL,WRAP);
        search=ui.input("Поиск по задачам",query,InputType.TYPE_CLASS_TEXT,false);
        search.setContentDescription("Поиск по задачам");
        search.setTextSize(14);
        search.setMinHeight(ui.dp(42));
        search.setCompoundDrawables(ui.icon(R.drawable.ic_search,ui.MUTED,17),null,null,null);
        search.setCompoundDrawablePadding(ui.dp(6));
        ui.grow(tools,search);
        ui.gap(tools,6);
        filterButton=ui.chip(FILTER[filter]+" ▾",false,this::filterDialog);
        filterButton.setSingleLine(true);
        filterButton.setEllipsize(TextUtils.TruncateAt.END);
        filterButton.setMaxWidth(ui.dp(148));
        tools.addView(filterButton);
        surface=ui.column();
        ui.grow(ui.panel,surface);
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence value,int start,int count,int after) { }
            public void afterTextChanged(Editable value) { }
            public void onTextChanged(CharSequence value,int start,int before,int count) {
                query=value.toString();
                java.util.Arrays.fill(scroll,0);
                drawBoard();
            }
        });
        refresh(records);
    }

    void refresh(JSONArray records) {
        if (surface==null || surface.getParent()!=ui.panel) return;
        all=items(ui,store,records);
        if (moving) pending=true;
        else drawBoard();
    }

    private void filterDialog() {
        new AlertDialog.Builder(ui).setTitle("Показать задачи")
                .setSingleChoiceItems(FILTER,filter,(dialog,which)->{
                    filter=which;
                    if (which==2) archive=false;
                    filterButton.setText(FILTER[which]+" ▾");
                    java.util.Arrays.fill(scroll,0);
                    dialog.dismiss();
                    drawBoard();
                }).setNegativeButton("Закрыть",null).show();
    }

    private boolean matches(Item item,String today,String needle) {
        switch (filter) {
            case 1: if (!today.equals(item.due) && !today.equals(item.eventDate)) return false; break;
            case 2: if (!(item.done() || item.late(today))) return false; break;
            case 3: if (!item.important) return false; break;
            case 4: if (!MailRules.REVIEW.equals(item.kind)) return false; break;
            case 5: if (!MailRules.MEETING.equals(item.kind)) return false; break;
            case 6: if (!MailRules.COMMISSION.equals(item.kind)) return false; break;
            case 7: if (!item.personal()) return false; break;
            case 8: if (!item.due.isEmpty() || !item.eventDate.isEmpty()) return false; break;
            default: break;
        }
        if (needle.isEmpty()) return true;
        String line=item.title+" "+item.kind+" "+item.project+" "+item.notes+" "+item.sender+" "+day(item.due);
        if (item.message!=null) line+=" "+item.message.optString("originalNumber")+" "+item.message.optString("subject");
        return line.toLowerCase(Locale.ROOT).contains(needle);
    }

    private void drawBoard() {
        if (surface==null || surface.getParent()!=ui.panel || moving) return;
        surface.removeAllViews();
        String today=LocalDate.now(MSK).toString();
        String needle=query.trim().toLowerCase(Locale.ROOT);
        List<List<Item>> lanes=new ArrayList<>();
        for (int i=0;i<4;i++) lanes.add(new ArrayList<>());
        for (Item item : all) if (matches(item,today,needle)) lanes.get(index(item.state)).add(item);
        if (!selectedOnce) {
            for (int lane=0;lane<3;lane++) if (!lanes.get(lane).isEmpty()) {
                selected=lane;
                selectedOnce=true;
                break;
            }
        }

        boolean wide=ui.getResources().getConfiguration().screenWidthDp>=720;
        LinearLayout tabs=ui.row();
        ui.pad(tabs,10,4);
        surface.addView(tabs,FILL,WRAP);
        for (int i=0;i<3;i++) {
            final int lane=i;
            boolean active=!archive && (wide || i==selected);
            String label=(i==2 ? "Ожидаю" : LABELS[i])+"  "+lanes.get(i).size();
            TextView control=ui.button(label,active ? ui.PRIMARY_TEXT : ui.INK,active ? ui.TEAL : ui.PAPER,
                    ()->{ selected=lane; archive=false; selectedOnce=true; drawBoard(); });
            ui.pad(control,3,3);
            control.setMinHeight(ui.dp(42));
            control.setTextSize(13);
            control.setSelected(active);
            control.setContentDescription(LABELS[i]+", задач "+lanes.get(i).size());
            dropTarget(control,i);
            if (i>0) ui.gap(tabs,5);
            ui.grow(tabs,control);
        }
        LinearLayout columns=ui.row();
        columns.setBackground(boardPattern());
        ui.grow(surface,columns);
        if (archive) lane(columns,lanes.get(3),3,today);
        else if (wide) for (int i=0;i<3;i++) lane(columns,lanes.get(i),i,today);
        else lane(columns,lanes.get(selected),selected,today);
        LinearLayout finish=ui.row();
        ui.pad(finish,10,6);
        surface.addView(finish,FILL,WRAP);
        TextView done=ui.button(archive ? "‹   Вернуться на доску" : "✓   Выполнено",
                ui.TEAL,ui.LIGHT_TEAL,()->{
                    if (archive) { archive=false; drawBoard(); }
                    else toast("Удерживайте стикер и перетащите его сюда");
                });
        if (!archive) {
            dropTarget(done,3);
            done.setContentDescription("Выполнено. Перетащите задачу сюда");
        }
        ui.grow(finish,done);
        if (!archive) {
            ui.gap(finish,8);
            finish.addView(ui.button("Архив  "+lanes.get(3).size(),ui.INK,ui.PAPER,()->{
                if (filter==2) {
                    filter=0;
                    filterButton.setText(FILTER[0]+" ▾");
                    scroll[3]=0;
                }
                archive=true;
                drawBoard();
            }));
        }
        ui.appear(columns);
    }

    private BitmapDrawable boardPattern() {
        int side=ui.dp(18);
        Bitmap tile=Bitmap.createBitmap(side,side, Bitmap.Config.ARGB_8888);
        tile.eraseColor(ui.PAPER);
        Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
        paint.setColor(ui.LINE);
        new Canvas(tile).drawCircle(side/2f,side/2f,ui.dp(1),paint);
        BitmapDrawable grid=new BitmapDrawable(ui.getResources(),tile);
        grid.setTileModeXY(Shader.TileMode.REPEAT,Shader.TileMode.REPEAT);
        return grid;
    }

    private void lane(LinearLayout columns,List<Item> lane,int state,String today) {
        ListView list=new ListView(ui);
        columns.addView(list,new LinearLayout.LayoutParams(0,FILL,1f));
        list.setSelector(android.R.color.transparent);
        list.setDivider(null);
        list.setClipToPadding(false);
        list.setPadding(ui.dp(8),0,ui.dp(8),ui.dp(10));
        list.setCacheColorHint(Color.TRANSPARENT);
        TextView hint=ui.label(archive ? "Выполненные задачи · "+lane.size() :
                (ui.getResources().getConfiguration().screenWidthDp>=720 ? LABELS[state] :
                        "Удерживайте стикер и перетащите на статус"),12,ui.MUTED,true);
        ui.pad(hint,3,9);
        hint.setGravity(Gravity.CENTER);
        list.addHeaderView(hint,null,false);
        if (lane.isEmpty()) {
            TextView empty=ui.label(!query.trim().isEmpty() || filter!=0 ? "Нет совпадений" :
                    archive ? "В архиве пока пусто" : "Здесь пока нет задач",16,ui.MUTED,false);
            empty.setGravity(Gravity.CENTER);
            ui.pad(empty,12,30);
            list.addHeaderView(empty,null,false);
            if (!archive) list.addFooterView(ui.button("Создать задачу",ui.TEAL,ui.LIGHT_TEAL,
                    ()->{selected=state;create();}),null,true);
        }
        list.setAdapter(new BaseAdapter(){
            public int getCount() {return lane.size();}
            public Item getItem(int i) {return lane.get(i);}
            public long getItemId(int i) {return i;}
            public View getView(int i, View reused,ViewGroup parent) {
                return sticker(lane.get(i),state,today);
            }
        });
        list.setSelection(Math.min(scroll[state],lane.size()));
        list.setOnScrollListener(new android.widget.AbsListView.OnScrollListener(){
            public void onScrollStateChanged(android.widget.AbsListView view,int value) {
                if (value==SCROLL_STATE_IDLE) scroll[state]=view.getFirstVisiblePosition();
            }
            public void onScroll(android.widget.AbsListView view,int first,int count,int total) { }
        });
        list.setOnItemClickListener((parent,view,position,id)->{
            Object row=parent.getItemAtPosition(position);
            if (row instanceof Item) open((Item) row);
        });
        list.setOnItemLongClickListener((parent,view,position,id)->{
            Object row=parent.getItemAtPosition(position);
            if (!(row instanceof Item) || writing) return false;
            Item item=(Item) row;
            if (item.cancelled) { open(item); return true; }
            moving=view.startDragAndDrop(ClipData.newPlainText("Задача","MailPilot"),
                    shadow(view),item,0);
            if (moving) {
                view.setAlpha(.38f);
                dragged=view;
            }
            return moving;
        });
        dropTarget(list,state);
    }

    private View dragged;

    private View.DragShadowBuilder shadow(View view) {
        float scale=Math.min(1f,ui.dp(174)/(float)Math.max(1,view.getWidth()));
        return new View.DragShadowBuilder(view) {
            @Override public void onProvideShadowMetrics(Point size,Point touch) {
                size.set(Math.round(view.getWidth()*scale)+ui.dp(20),Math.round(view.getHeight()*scale)+ui.dp(20));
                touch.set(size.x/2,size.y-ui.dp(20));
            }
            @Override public void onDrawShadow(Canvas canvas) {
                canvas.save();
                canvas.translate(ui.dp(10),ui.dp(10));
                canvas.scale(scale,scale);
                canvas.rotate(-4f,view.getWidth()/2f,view.getHeight()/2f);
                super.onDrawShadow(canvas);
                canvas.restore();
            }
        };
    }

    private void dropTarget(View target, int state) {
        target.setOnDragListener((view,event)->{
            if (!(event.getLocalState() instanceof Item)) return false;
            Item item=(Item)event.getLocalState();
            switch(event.getAction()) {
                case DragEvent.ACTION_DRAG_STARTED:
                    return !item.cancelled;
                case DragEvent.ACTION_DRAG_ENTERED:
                    if (index(item.state)!=state) {
                        GradientDrawable ring=ui.shape((ui.TEAL&0xffffff)|0x22000000,10);
                        ring.setStroke(ui.dp(2),ui.TEAL);
                        view.setForeground(ring);
                    }
                    break;
                case DragEvent.ACTION_DRAG_EXITED:
                    view.setForeground(null);
                    break;
                case DragEvent.ACTION_DROP:
                    view.setForeground(null);
                    if (index(item.state)==state) return false;
                    view.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY);
                    setState(item,state);
                    break;
                case DragEvent.ACTION_DRAG_ENDED:
                    view.setForeground(null);
                    if (dragged!=null) dragged.setAlpha(1f);
                    dragged=null;
                    moving=false;
                    if (pending) {
                        pending=false;
                        surface.post(this::drawBoard);
                    }
                    break;
                default: break;
            }
            return true;
        });
    }

    private static String day(String iso) {
        try { return LocalDate.parse(iso).format(DATE); }
        catch (RuntimeException invalid) { return ""; }
    }

    private String schedule(Item item) {
        if (item.cancelled) return "Отменено";
        String date = day(first(item.eventDate,item.due));
        if (!item.time.isEmpty()) date += (date.isEmpty() ? "" : " · ") + item.time;
        return (item.moved ? "Перенос · " : "") + first(date,"Без срока");
    }

    private static int mix(int color,int other,float weight) {
        return Color.rgb((int)(Color.red(color)*(1-weight)+Color.red(other)*weight),
                (int)(Color.green(color)*(1-weight)+Color.green(other)*weight),
                (int)(Color.blue(color)*(1-weight)+Color.blue(other)*weight));
    }

    private View sticker(Item item, int state, String today) {
        FrameLayout card=new FrameLayout(ui);
        int theme=ui.dark?1:0;
        int fill=mix(FILLS[theme][state],ui.PAPER,.26f), tape=TAPE[theme][state];
        GradientDrawable paper=new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{mix(fill,Color.WHITE,ui.dark?.035f:.18f),fill});
        paper.setCornerRadius(ui.dp(7));
        paper.setStroke(ui.dp(1),mix(tape,fill,.5f));
        LinearLayout note=ui.column();
        note.setBackground(paper);
        note.setElevation(ui.dp(2));
        ui.pad(note,14,13);
        FrameLayout.LayoutParams box=new FrameLayout.LayoutParams(FILL,WRAP);
        box.setMargins(ui.dp(3),ui.dp(10),ui.dp(3),ui.dp(5));
        card.addView(note,box);
        View strip=new View(ui);
        strip.setBackground(ui.shape((tape&0xffffff)|0x99000000,1));
        strip.setRotation((item.id.hashCode()&1)==0 ? -4 : 4);
        strip.setElevation(ui.dp(3));
        FrameLayout.LayoutParams pin=new FrameLayout.LayoutParams(ui.dp(48),ui.dp(10),Gravity.TOP|Gravity.CENTER_HORIZONTAL);
        pin.topMargin=ui.dp(5);
        card.addView(strip,pin);
        int ink=ui.dark?0xfff7f8fb:0xff202e36;
        int dim=mix(ink,fill,.21f);
        LinearLayout heading=ui.row();
        note.addView(heading,FILL,WRAP);
        ui.grow(heading,ui.line((item.important?"★  ":"")+item.kind,12,dim,true));
        if (!item.project.isEmpty() && !"Без объекта".equals(item.project)) {
            TextView project=ui.badge(item.project,ink,mix(fill,ui.dark?Color.BLACK:Color.WHITE,.42f));
            project.setMaxWidth(ui.dp(98));
            heading.addView(project);
        }
        ui.gap(note,7);
        TextView title=ui.label(item.title,17,ink,true);
        title.setMaxLines(3);
        title.setEllipsize(TextUtils.TruncateAt.END);
        note.addView(title);
        String secondary=item.personal()?item.notes:item.sender;
        if (!secondary.isEmpty()) {
            ui.gap(note,3);
            note.addView(ui.line(secondary,13,dim,false));
        }
        ui.gap(note,12);
        boolean late=item.late(today);
        int deadlineColor=late?(ui.dark?0xffffb9ae:0xff972d21):ink;
        LinearLayout bottom=ui.row();
        note.addView(bottom,FILL,WRAP);
        ui.grow(bottom,ui.label((late && !item.moved?"Просрочено · ":"")+schedule(item),13,deadlineColor,true));
        if (item.messages.size()>1) {
            TextView linked=ui.line(" "+item.messages.size(),12,dim,true);
            linked.setCompoundDrawables(ui.icon(R.drawable.ic_mail,dim,15),null,null,null);
            bottom.addView(linked);
        }
        if (item.manualDue && !item.eventDate.isEmpty() && !item.due.equals(item.eventDate))
            note.addView(ui.label("Срок задачи · "+day(item.due),13,deadlineColor,true));
        card.setContentDescription(item.kind+". "+item.title+". "+item.project+". "+schedule(item)+". "+LABELS[state]);
        return card;
    }

    void open(Item item) {
        if (item==null) return;
        LinearLayout body=ui.column();
        ui.pad(body,18,16);
        ScrollView scrollView=scroll(body);
        body.addView(ui.label(item.title,19,ui.INK,true));
        ui.gap(body,8);
        body.addView(ui.label(item.kind+(item.project.isEmpty() || "Без объекта".equals(item.project) ? "" : " · "+item.project),14,ui.MUTED,true));
        ui.gap(body,6);
        body.addView(ui.label(schedule(item),16,item.cancelled?ui.AMBER:ui.TEAL,true));
        if (item.manualDue && !item.eventDate.isEmpty() && !item.due.equals(item.eventDate))
            body.addView(ui.label("Срок задачи · "+day(item.due),14,ui.INK,false));
        if (!item.notes.isEmpty() && !item.notes.equals(item.title)) {
            ui.gap(body,10);
            TextView notes=ui.label(item.notes,15,ui.INK,false);
            notes.setTextIsSelectable(true);
            body.addView(notes);
        }
        AlertDialog dialog=new AlertDialog.Builder(ui).setView(scrollView).setNegativeButton("Закрыть",null).create();
        ui.gap(body,12);
        if (!item.cancelled) {
            body.addView(ui.button("Статус · "+LABELS[index(item.state)]+"  ▾",ui.INK,ui.LIGHT_TEAL,()->{
                dialog.dismiss();
                chooseState(item);
            }),FILL,WRAP);
            ui.gap(body,6);
            body.addView(ui.button(item.done()?"Вернуть в работу":"✓   Выполнено",ui.PRIMARY_TEXT,ui.TEAL,()->{
                dialog.dismiss();
                setState(item,item.done()?1:3);
            }),FILL,WRAP);
        }
        if (item.personal()) {
            body.addView(ui.button("Изменить",ui.TEAL,ui.PAPER,()->{dialog.dismiss();edit(item);}));
            body.addView(ui.button("Удалить",ui.dark?0xffffb9ae:0xff972d21,ui.PAPER,()->{
                dialog.dismiss();
                new AlertDialog.Builder(ui).setTitle("Удалить задачу?").setMessage(item.title)
                        .setNegativeButton("Отмена",null).setPositiveButton("Удалить",(d,w)->
                            save("Задача удалена",owner->TaskReplica.edit(store,owner,item.id,null),-1)).show();
            }));
        } else {
            if (!item.cancelled) body.addView(ui.button("Изменить срок задачи",ui.TEAL,ui.PAPER,()->{
                dialog.dismiss();
                pickDate(item.due,date->save("Срок обновлён",owner->store.setTasksDue(item.sources,date),-1),"Автоматически");
            }));
            ui.section(body,item.messages.size()>1 ? "Связанные письма · "+item.messages.size() : "Исходное письмо");
            for (int i=item.messages.size()-1;i>=0;i--) {
                JSONObject source=item.messages.get(i);
                TextView link=ui.button(STAMP.format(Instant.ofEpochMilli(source.optLong("timestamp")))+"\n"
                        +first(source.optString("subject"),"Без темы"),ui.TEAL,ui.PAPER,()->{
                            dialog.dismiss();
                            openLetter.accept(source);
                        });
                link.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
                link.setMaxLines(3);
                link.setEllipsize(TextUtils.TruncateAt.END);
                link.setCompoundDrawables(null,null,ui.icon(R.drawable.ic_next,ui.TEAL,18),null);
                ui.pad(link,0,9);
                body.addView(link,FILL,WRAP);
                ui.divider(body);
            }
        }
        dialog.show();
    }

    private ScrollView scroll(LinearLayout body) {
        ScrollView scroll=new ScrollView(ui);
        scroll.setBackgroundColor(ui.PAPER);
        scroll.addView(body,FILL,WRAP);
        return scroll;
    }

    private void chooseState(Item item) {
        new AlertDialog.Builder(ui).setTitle("Переместить задачу")
                .setSingleChoiceItems(LABELS,index(item.state),(dialog,state)->{
                    dialog.dismiss();
                    if (index(item.state)!=state) setState(item,state);
                }).setNegativeButton("Отмена",null).show();
    }

    private void setState(Item item,int target) {
        if (item.cancelled) return;
        save(target==3?"Задача в архиве":LABELS[target],owner->{
            if (item.personal()) write(owner,item,STATES[target]);
            else store.setTasks(item.sources,STATES[target]);
        },target);
    }

    private void pickDate(String iso, Consumer<String> callback, String reset) {
        LocalDate initial;
        try { initial=LocalDate.parse(iso); }
        catch (RuntimeException e) { initial=LocalDate.now(MSK); }
        DatePickerDialog picker=new DatePickerDialog(ui,(view,y,m,d)->callback.accept(LocalDate.of(y,m+1,d).toString()),
                initial.getYear(),initial.getMonthValue()-1,initial.getDayOfMonth());
        picker.setButton(DatePickerDialog.BUTTON_NEUTRAL,reset,(d,w)->callback.accept(""));
        picker.show();
    }

    void create() { edit(null); }

    private void edit(Item item) {
        boolean isNew=item==null;
        LinearLayout body=ui.column();
        ui.pad(body,18,18);
        body.addView(ui.label(isNew?"Новая задача":"Изменить задачу",20,ui.INK,true));
        ui.gap(body,12);
        EditText title=ui.input("Что нужно сделать?",isNew?"":item.title,InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_CAP_SENTENCES,false);
        title.setFilters(new InputFilter[]{new InputFilter.LengthFilter(220)});
        body.addView(title);
        ui.gap(body,10);
        EditText notes=ui.input("Подробности и заметки",isNew?"":item.notes,InputType.TYPE_CLASS_TEXT
                |InputType.TYPE_TEXT_FLAG_CAP_SENTENCES|InputType.TYPE_TEXT_FLAG_MULTI_LINE,true);
        notes.setFilters(new InputFilter[]{new InputFilter.LengthFilter(3000)});
        notes.setMinLines(3);
        notes.setMaxLines(6);
        notes.setGravity(Gravity.TOP|Gravity.START);
        body.addView(notes);
        ui.gap(body,8);
        String[] due={isNew?"":item.due};
        EditText project=ui.input("Название проекта (необязательно)",
                isNew || "Без объекта".equals(item.project)?"":item.project,InputType.TYPE_CLASS_TEXT,false);
        project.setFilters(new InputFilter[]{new InputFilter.LengthFilter(80)});
        int[] state={isNew?selected:index(item.state)};
        body.addView(project);
        ui.gap(body,8);
        choice(body,"Статус",LABELS,state);
        TextView deadline=ui.button("Срок · "+first(day(due[0]),"Без срока")+"  ▾",ui.TEAL,ui.PAPER,()->{});
        deadline.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);
        deadline.setOnClickListener(v->pickDate(due[0],value->{
            due[0]=value;
            deadline.setText("Срок · "+first(day(due[0]),"Без срока")+"  ▾");
        },"Без срока"));
        body.addView(deadline,FILL,WRAP);
        CheckBox priority=new CheckBox(ui);
        priority.setText("Важная задача");
        priority.setTextColor(ui.INK);
        priority.setButtonTintList(android.content.res.ColorStateList.valueOf(ui.TEAL));
        priority.setChecked(!isNew && item.important);
        priority.setMinHeight(ui.dp(44));
        body.addView(priority);
        boolean sync=false;
        try {sync=store.settings().optBoolean("taskSync");} catch (JSONException ignored) {}
        body.addView(ui.label(sync?"Синхронизация задач включена":"Хранится на этом телефоне",13,ui.MUTED,false));
        AlertDialog dialog=new AlertDialog.Builder(ui).setView(scroll(body))
                .setNegativeButton("Отмена",null).setPositiveButton("Сохранить",null).create();
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String name=title.getText().toString().trim();
            if (name.isEmpty()) { title.setError("Введите название задачи"); title.requestFocus(); return; }
            String projectName=project.getText().toString().trim();
            if (projectName.matches("(?s).*\\p{Cc}.*")) {
                project.setError("Введите название проекта в одну строку");
                project.requestFocus();
                return;
            }
            if (writing) return;
            try {
                JSONObject source=new JSONObject().put("id",isNew?"local:"+UUID.randomUUID():item.id)
                        .put("title",name).put("notes",notes.getText().toString().trim())
                        .put("project",projectName.isEmpty()?"Без объекта":projectName).put("important",priority.isChecked()).put("dueDate",due[0]);
                Item edited=new Item(source,true);
                dialog.dismiss();
                save(isNew?"Задача создана":"Изменения сохранены",owner->write(owner,edited,STATES[state[0]]),state[0],edited);
            } catch (JSONException e) { toast("Не удалось сохранить задачу"); }
        });
    }

    private void choice(LinearLayout box,String title,String[] options,int[] selected) {
        TextView control=ui.button(title+" · "+options[selected[0]]+"  ▾",ui.TEAL,ui.PAPER,()->{});
        control.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);
        control.setOnClickListener(v->new AlertDialog.Builder(ui).setTitle(title).setSingleChoiceItems(options,selected[0],
                (dialog,which)->{
                    selected[0]=which;
                    control.setText(title+" · "+options[which]+"  ▾");
                    dialog.dismiss();
                }).setNegativeButton("Отмена",null).show());
        box.addView(control,FILL,WRAP);
    }

    private void write(String owner,Item item,String state) throws Exception {
        JSONObject row=new JSONObject().put("id",item.id).put("title",item.title).put("notes",item.notes)
                .put("taskState",state).put("project",item.project).put("important",item.important).put("dueDate",item.due);
        TaskReplica.edit(store,owner,item.id,row);
    }

    private interface Change { void run(String owner) throws Exception; }

    private void save(String feedback,Change action,int target) {
        save(feedback,action,target,null);
    }

    private void save(String feedback,Change action,int target,Item edited) {
        if (writing) { toast("Дождитесь сохранения"); return; }
        String owner=mailbox(store);
        if (owner.isEmpty()) { toast("Подключите почту"); return; }
        writing=true;
        AsyncTask.SERIAL_EXECUTOR.execute(()->{
            boolean ok=false;
            try {
                synchronized(MobileStore.NETWORK) {
                    if (owner.equals(mailbox(store))) {
                        action.run(owner);
                        ok=true;
                    }
                }
            } catch (Exception ignored) { /* Surface the failure without disclosing mailbox data. */ }
            final boolean saved=ok;
            ui.runOnUiThread(()->{
                writing=false;
                if (ui.isDestroyed() || ui.isFinishing() || !owner.equals(mailbox(store))) return;
                if (!saved) { toast("Задача не сохранена. Обновите почту и повторите."); return; }
                if (target>=0 && target<3) {
                    selected=target;
                    selectedOnce=true;
                    archive=false;
                    scroll[target]=0;
                }
                if (edited!=null && surface!=null && surface.getParent()==ui.panel
                        && !matches(edited,LocalDate.now(MSK).toString(),query.trim().toLowerCase(Locale.ROOT))) {
                    filter=0;
                    filterButton.setText(FILTER[0]+" ▾");
                    if (!query.isEmpty()) search.setText("");
                }
                changed.run();
                toast(feedback);
            });
        });
    }

    private void toast(String text) {
        Toast.makeText(ui,text,Toast.LENGTH_SHORT).show();
    }
}
