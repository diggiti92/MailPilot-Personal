package ru.mailpilot.personal;

import android.app.AlertDialog;
import android.graphics.Color;
import android.os.Bundle;
import android.text.*;
import android.view.*;
import android.widget.*;
import java.util.*;
import java.util.function.Consumer;
import org.json.JSONObject;

/** A compact register with expandable, independently filtered package history. */
final class RegisterView {
    private final MailLayout ui;
    private final Consumer<JSONObject> open;
    private RegistryData data;
    private ListView table;
    private TextView totals;
    private LinearLayout tools;
    private Entries adapter;
    private String query="",month="",anchor="",code="",saveId="",project="";
    private boolean ascending,attachments,full;
    private int kind,direction,sort,offset;
    private static final String[] SORT={"Дата и время","Контрагент","Исх. №","Шифр РД","Ревизия"};
    private static final String[] KINDS={"Все письма","Только РД","Встречи"};
    private static final String[] DIRECTIONS={"Оба направления","Входящие","Исходящие"};
    private final List<RegistryData.Row> filtered=new ArrayList<>();

    RegisterView(MailLayout layout,Consumer<JSONObject> open){
        this.ui=layout; this.open=open;
    }
    void save(Bundle b){
        remember();
        b.putBoolean("registryFull",full);
        b.putString("registryProject",project);
        b.putStringArray("registry",new String[]{query,month,anchor,code,saveId});
        b.putIntArray("options",new int[]{kind,direction,sort,ascending?1:0,attachments?1:0,offset});
    }
    void restore(Bundle b){
        full=b.getBoolean("registryFull");
        project=b.getString("registryProject","");
        String[] s=b.getStringArray("registry"); int[] n=b.getIntArray("options");
        if(s==null||n==null)return;
        query=s[0];month=s[1];anchor=s[2];code=s[3];saveId=s[4];
        kind=n[0];direction=n[1];sort=n[2];ascending=n[3]!=0;attachments=n[4]!=0;offset=n[5];
    }
    void remember(){
        if(table!=null && adapter!=null && table.getChildCount()>0) {
            int p=table.getFirstVisiblePosition();
            if(p>=0 && p<adapter.getCount()){
                Entry e=adapter.getItem(p);
                saveId=e.event?anchor:e.row.id; offset=table.getChildAt(0).getTop();
            }
        }
    }
    void detach(){remember();table=null;tools=null;adapter=null;totals=null;data=null;filtered.clear();}
    void focus(String id,String chosen){
        reset();anchor=id;code=chosen;saveId=id;offset=0;
    }
    void reset(){query=month=anchor=code=saveId=project="";kind=direction=sort=offset=0;ascending=attachments=false;}
    boolean closeHistory(){
        if(anchor.isEmpty())return false;
        String old=anchor;anchor=code=""; if(adapter!=null){adapter.fill();seek(old,0);}return true;
    }
    void displayControl(){
        TextView display=ui.actionIcon(R.drawable.ic_table,full?"Основные поля":"Все поля реестра",full?ui.BRAND:0xffffffff,()->{});
        display.setSelected(full);
        display.setOnClickListener(v->{
            full=!full;
            display.setSelected(full);
            display.setContentDescription(full?"Основные поля":"Все поля реестра");
            display.setCompoundDrawables(ui.icon(R.drawable.ic_table,full?ui.BRAND:0xffffffff,22),null,null,null);
            if(adapter!=null)adapter.notifyDataSetChanged();
        });
        ui.toolbar.addView(display);
    }
    void show(RegistryData index){
        data=index;
        LinearLayout search=ui.row();
        ui.pad(search,12,8);ui.panel.addView(search);
        EditText field=ui.input("Шифр, номер, отправитель…",query,InputType.TYPE_CLASS_TEXT,false);
        field.setContentDescription("Поиск по реестру");
        field.setCompoundDrawables(ui.icon(R.drawable.ic_search,ui.MUTED,18),null,null,null);
        field.setCompoundDrawablePadding(ui.dp(7));field.setTextSize(15);
        ui.grow(search,field);
        search.addView(ui.actionIcon(R.drawable.ic_close,"Очистить фильтры",ui.MUTED,()->{
            reset();field.setText("");apply(true);chips();
        }));
        tools=ui.strip(ui.panel); chips();
        LinearLayout stats=ui.row();ui.pad(stats,12,2);ui.panel.addView(stats);
        totals=ui.line("",13,ui.MUTED,true);ui.grow(stats,totals);
        LinearLayout head=ui.row();ui.pad(head,12,9);head.setBackgroundColor(ui.UNREAD);
        head.addView(header("Дата",0),ui.dp(68),-2);
        ui.grow(head,header("От кого / кому",1));
        head.addView(header("Шифр · рев.",3),ui.dp(wide()?160:104),-2);
        if(wide())head.addView(header("Исх. №",2),ui.dp(108),-2);
        ui.panel.addView(head);ui.divider(ui.panel);
        table=new ListView(ui);table.setCacheColorHint(ui.PAPER);table.setBackgroundColor(ui.PAPER);
        table.setDivider(ui.ruleDrawable());table.setDividerHeight(ui.dp(1));ui.grow(ui.panel,table);
        adapter=new Entries();table.setAdapter(adapter);
        TextView empty=ui.label("Нет писем по выбранным условиям.\nИзмените фильтры или обновите почту.",15,ui.MUTED,false);
        empty.setGravity(Gravity.CENTER);ui.pad(empty,16,20);ui.grow(ui.panel,empty);
        table.setEmptyView(empty);
        field.addTextChangedListener(new TextWatcher(){
            public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            public void afterTextChanged(Editable s){}
            public void onTextChanged(CharSequence s,int start,int before,int count){
                if(table==null)return;
                query=s.toString();apply(true);
            }
        });
        apply(false);
        if(!saveId.isEmpty())seek(saveId,offset);
    }
    private boolean wide(){return ui.getResources().getConfiguration().screenWidthDp>=600;}
    private TextView header(String label,int order){
        TextView h=ui.line(label,12,ui.MUTED,true);h.setOnClickListener(v->sort(order));return h;
    }
    private void sort(int order){
        ascending=sort==order?!ascending:order!=0;sort=order;apply(true);chips();
    }
    private void select(String title,String[] choices,int selected,java.util.function.IntConsumer done){
        new AlertDialog.Builder(ui).setTitle(title).setSingleChoiceItems(choices,selected,(d,i)->{
            d.dismiss();done.accept(i);apply(true);chips();
        }).show();
    }
    private void tool(String title,boolean on,Runnable action){
        tools.addView(ui.chip(title,on,action));ui.gap(tools,6);
    }
    private String monthOf(RegistryData.Row row){
        return row.date.length()==10?row.date.substring(3):"";
    }
    private void chips(){
        tools.removeAllViews();
        tool(kind==0?"Все письма ▾":KINDS[kind]+" ▾",kind!=0,()->select("Вид письма",KINDS,kind,i->kind=i));
        Set<String> names=new TreeSet<>(String.CASE_INSENSITIVE_ORDER);
        for(RegistryData.Row row:data.rows)if(!row.project.isEmpty())names.add(row.project);
        if(!names.contains(project))project="";
        if(names.size()>(names.contains(MailRules.NO_PROJECT)?1:0)){
            tool(project.isEmpty()?"Проект ▾":project+" ▾",!project.isEmpty(),()->{
                List<String> options=new ArrayList<>(names);
                options.add(0,"Все проекты");
                int current=0;
                for(int i=1;i<options.size();i++)if(options.get(i).equalsIgnoreCase(project))current=i;
                select("Проект",options.toArray(new String[0]),current,i->project=i==0?"":options.get(i));
            });
        }
        tool(direction==0?"Вход. / исх. ▾":DIRECTIONS[direction]+" ▾",direction!=0,
            ()->select("Направление",DIRECTIONS,direction,i->direction=i));
        tool(month.isEmpty()?"Все месяцы ▾":month+" ▾",!month.isEmpty(),()->{
            LinkedHashSet<String> m=new LinkedHashSet<>();m.add("Все месяцы");
            for(RegistryData.Row r:data.rows)if(!monthOf(r).isEmpty())m.add(monthOf(r));
            String[] a=m.toArray(new String[0]);select("Месяц",a,Math.max(0,Arrays.asList(a).indexOf(month)),i->month=i==0?"":a[i]);
        });
        tool(SORT[sort]+(ascending?" ↑":" ↓"),sort!=0||ascending,
                ()->select("Повторный выбор меняет порядок",SORT,sort,this::sort));
        tool("С файлами",attachments,()->{attachments=!attachments;apply(true);chips();});
    }
    private String value(RegistryData.Row row){
        switch(sort){case 1:return row.party;case 2:return row.number;case 3:return row.code;default:return row.revision;}
    }
    private Integer numeric(String value){
        if(value.isEmpty() || !Character.isDigit(value.charAt(0)))return null;
        try{return Integer.valueOf(value);}catch(NumberFormatException ignored){return null;}
    }
    private int compare(RegistryData.Row a,RegistryData.Row b){
        int n;
        if(sort==0)n=Long.compare(a.timestamp,b.timestamp);
        else {
            String left=value(a),right=value(b);
            if(left.isEmpty()!=right.isEmpty())return left.isEmpty()?1:-1;
            Integer x=numeric(left),y=numeric(right);
            if(x!=null && y!=null)n=Integer.compare(x,y);
            else if(x!=null || y!=null)n=x==null?1:-1;
            else n=left.compareToIgnoreCase(right);
        }
        return ascending?n:-n;
    }
    private void apply(boolean clear){
        if(clear){anchor=code=saveId="";offset=0;}
        filtered.clear();
        RegistryData.Search search=query.trim().isEmpty()?null:new RegistryData.Search(query);
        for(RegistryData.Row r:data.rows){
            if(kind==1 && r.codes.isEmpty() || kind==2 && !r.letter.optBoolean("invitation"))continue;
            if(direction==1 && r.outgoing || direction==2 && !r.outgoing)continue;
            if(!month.isEmpty() && !month.equals(monthOf(r)))continue;
            if(!project.isEmpty() && !project.equalsIgnoreCase(r.project))continue;
            if(attachments && (r.letter.optJSONArray("parts")==null || r.letter.optJSONArray("parts").length()==0))continue;
            if(search!=null && !r.contains(search))continue;
            filtered.add(r);
        }
        if(sort!=0 || ascending)filtered.sort(this::compare);
        totals.setText("Писем  "+filtered.size()+" / "+data.rows.size());
        adapter.fill();if(clear)table.setSelection(0);
    }
    List<RegistryData.Row> selection(){return new ArrayList<>(filtered);}
    private void seek(String id,int shift){
        for(int p=0;p<adapter.getCount();p++){
            Entry e=adapter.getItem(p);
            if(!e.event && e.row.id.equals(id)){table.setSelectionFromTop(p,shift);return;}
        }
    }
    private void toggle(RegistryData.Row r){
        if(anchor.equals(r.id)){closeHistory();return;}
        if(r.codes.isEmpty()){open.accept(r.letter);return;}
        if(r.codes.size()==1){expand(r,r.codes.get(0));return;}
        String[] a=r.codes.toArray(new String[0]);
        new AlertDialog.Builder(ui).setTitle("История комплекта").setItems(a,(d,i)->expand(r,a[i])).show();
    }
    private void expand(RegistryData.Row r,String key){
        anchor=r.id;code=key;adapter.fill();seek(r.id,0);
    }
    private static class Entry{
        final RegistryData.Row row;final boolean event;final int pos,total;
        Entry(RegistryData.Row row,int pos,int total){this.row=row;event=pos>=0;this.pos=pos;this.total=total;}
    }
    private class Entries extends BaseAdapter {
        final List<Entry> all=new ArrayList<>();
        void fill(){
            all.clear();
            for(RegistryData.Row r:filtered){
                all.add(new Entry(r,-1,0));
                if(r.id.equals(anchor) && !code.isEmpty()){
                    List<RegistryData.Row> events=data.history(r,code);
                    for(int i=0;i<events.size();i++)all.add(new Entry(events.get(i),i,events.size()));
                }
            }
            notifyDataSetChanged();
        }
        public int getCount(){return all.size();}
        public Entry getItem(int i){return all.get(i);}
        public long getItemId(int i){return i;}
        public int getItemViewType(int i){return all.get(i).event?1:0;}
        public int getViewTypeCount(){return 2;}
        public View getView(int i,View old,ViewGroup parent){
            Entry e=all.get(i);
            if(e.event)return event(e);
            RegisterLine cell=old instanceof RegisterLine?(RegisterLine)old:new RegisterLine();
            cell.bind(e.row);return cell;
        }
    }
    private String withRev(String c,String r){return c+(r.isEmpty()?"":"  ·  рев. "+r);}
    private String topic(RegistryData.Row r){
        String text=r.topic;
        if(text.length()<4 || text.matches("(?iu)^(добрый день|здравствуйте|коллеги)[!, .]*$"))
            text=r.letter.optString("subject");
        return text.isEmpty()?"Без темы":text;
    }
    private class RegisterLine extends LinearLayout{
        TextView day,hour,party,number,rd,topic,details;
        RegisterLine(){
            super(ui);setOrientation(VERTICAL);ui.pad(this,12,10);
            LinearLayout top=ui.row();addView(top);
            LinearLayout stamp=ui.column();top.addView(stamp,ui.dp(68),-2);
            day=ui.line("",13,ui.INK,true);hour=ui.line("",12,ui.MUTED,false);
            stamp.addView(day);stamp.addView(hour);
            LinearLayout info=ui.column();ui.grow(top,info);
            party=ui.line("",14,ui.INK,true);number=ui.line("",12,ui.MUTED,false);info.addView(party);
            if(!wide())info.addView(number);
            rd=ui.label("",13,ui.TEAL,true);rd.setGravity(Gravity.CENTER_VERTICAL|Gravity.END);
            rd.setMinHeight(ui.dp(42));rd.setMaxLines(3);rd.setEllipsize(TextUtils.TruncateAt.END);
            top.addView(rd,ui.dp(wide()?160:104),-2);
            if(wide()){ui.pad(number,6,0);top.addView(number,ui.dp(108),-2);}
            LinearLayout bottom=ui.row();addView(bottom);ui.gap(this,2);
            topic=ui.line("",13,ui.MUTED,false);ui.grow(bottom,topic);
            details=ui.label("",14,ui.INK,false);details.setLineSpacing(ui.dp(3),1f);
            details.setPadding(0,ui.dp(8),0,0);addView(details);
        }
        void bind(RegistryData.Row r){
            boolean expanded=anchor.equals(r.id);
            setBackgroundColor(expanded?ui.LIGHT_TEAL:ui.PAPER);
            day.setText(r.date.length()==10?r.date.substring(0,6)+r.date.substring(8):r.date);
            hour.setText(r.time);
            party.setText((r.outgoing?"↗ ":"↙ ")+r.party);
            number.setText(r.number.isEmpty()?r.direction:"№ "+r.number);
            String key=expanded?code:r.code;
            for(String c:r.codes)if(!query.isEmpty() && c.toLowerCase(Locale.ROOT).contains(query.toLowerCase(Locale.ROOT)))key=c;
            String value=key.isEmpty()?"—":withRev(key,r.revision(key))+(r.codes.size()>1?" +"+(r.codes.size()-1):"");
            boolean history=!key.isEmpty();
            rd.setText(value+(!history?"":expanded?"  ▴":"  ▾"));
            rd.setContentDescription(key.isEmpty()?"Без шифра":history?"История комплекта "+key:key);
            rd.setOnClickListener(v->{if(history)toggle(r);else open.accept(r.letter);});
            boolean named=!r.project.isEmpty() && !MailRules.NO_PROJECT.equals(r.project);
            topic.setText((named?r.project+"  ·  ":"")+topic(r));
            details.setVisibility(full?View.VISIBLE:View.GONE);
            if(full){
                StringBuilder info=new StringBuilder(r.direction).append(" · ").append(r.party);
                if(named)info.append("\nПроект · ").append(r.project);
                if(!r.number.isEmpty())info.append("\nИсх. № ").append(r.number);
                if(!r.docDate.isEmpty())info.append(r.number.isEmpty()?"\nДата документа · ":" от ").append(r.docDate);
                for(String label:r.codes)info.append("\n").append(withRev(label,r.revision(label)));
                String subject=r.letter.optString("subject");
                if(!subject.isEmpty() && !subject.equals(topic(r)))info.append("\n").append(subject);
                info.append("\n").append(topic(r));
                String folder=r.letter.optString("folder");
                if(!folder.isEmpty())info.append("\nПапка · ").append("INBOX".equalsIgnoreCase(folder)?"Входящие":folder);
                details.setText(info);
            }
            setOnClickListener(v->open.accept(r.letter));
        }
    }
    private View event(Entry e){
        RegistryData.Row r=e.row;
        LinearLayout box=ui.column();ui.pad(box,17,10);box.setBackgroundColor(ui.UNREAD);
        if(e.pos==0){
            TextView title=ui.label("История комплекта  ·  "+e.total+"\n"+code,15,ui.TEAL,true);
            title.setOnClickListener(v->closeHistory());box.addView(title);ui.gap(box,10);
        }
        int tone=r.outgoing?ui.AMBER:ui.TEAL;
        box.addView(ui.label((r.id.equals(anchor)?"◉  ":"●  ")+r.date+"  "+r.time+(r.number.isEmpty()?"":"   № "+r.number),13,tone,true));
        TextView name=ui.line(withRev((r.outgoing?"Кому · ":"От · ")+r.party,r.revision(code)),14,ui.INK,true);box.addView(name);
        TextView body=ui.label(topic(r),13,ui.MUTED,false);
        body.setMaxLines(3);body.setEllipsize(TextUtils.TruncateAt.END);box.addView(body);
        if(!r.reason.isEmpty())box.addView(ui.label(r.reason,12,ui.MUTED,false));
        box.setOnClickListener(v->open.accept(r.letter));
        if(e.pos+1==e.total)box.addView(ui.chip("Свернуть историю",false,this::closeHistory));
        return box;
    }
}
