package ru.mailpilot.personal;

import android.animation.ValueAnimator;
import android.graphics.*;
import android.text.TextUtils;
import android.view.*;
import android.widget.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.function.*;
import org.json.*;

/** Local Moscow-day metrics and an agenda. Graphs are interactive, with text alternatives. */
final class DayView {
    private static final ZoneId MSK=ZoneId.of("Europe/Moscow");
    private static final Locale RU=new Locale("ru");
    private static final DateTimeFormatter DAY=DateTimeFormatter.ofPattern("dd.MM",RU);
    private final MailLayout ui;
    private final LocalDate today=LocalDate.now(MSK);
    private final List<TaskBoard.Item> active=new ArrayList<>();
    private final List<JSONObject> latest=new ArrayList<>();
    private final int[] in=new int[7],out=new int[7],counts=new int[3];
    private int late,unread;
    private final Consumer<JSONObject> letter;
    private final TaskBoard board;
    private final Runnable mail,tasks,daily;
    private final Consumer<LocalDate> calendar;
    private final Consumer<Integer> filter,boardFilter;

    DayView(MailLayout ui,JSONArray letters,List<TaskBoard.Item> items,TaskBoard board,String sent,
            Consumer<JSONObject> show,Runnable mail,Runnable tasks,Runnable daily,Consumer<LocalDate> calendar,Consumer<Integer> filter,Consumer<Integer> boardFilter){
        this.boardFilter=boardFilter;
        this.ui=ui;this.letter=show;this.board=board;this.tasks=tasks;this.daily=daily;
        this.mail=mail;this.calendar=calendar;this.filter=filter;
        for(int i=0;i<letters.length();i++){
            JSONObject m=letters.optJSONObject(i);
            if(m==null)continue;
            int day=(int)(6+Instant.ofEpochMilli(m.optLong("timestamp")).atZone(MSK).toLocalDate().toEpochDay()-today.toEpochDay());
            boolean outgoing=m.optBoolean("outgoing") || m.optString("folder").equalsIgnoreCase(sent);
            if(day>=0&&day<7)(outgoing?out:in)[day]++;
            if(!outgoing && "INBOX".equalsIgnoreCase(m.optString("folder"))){
                if(!m.optBoolean("seen"))unread++;
                if(latest.size()<3)latest.add(m);
            }
        }
        for(TaskBoard.Item t:items){
            if(t.done())continue;
            active.add(t);
            counts[MailRules.REVIEW.equals(t.kind)?0:t.eventDate.isEmpty()?2:1]++;
            if(t.late(today.toString()))late++;
        }
        active.sort(Comparator.comparing((TaskBoard.Item t)->date(t)).thenComparing(t->t.time));
    }
    private static String date(TaskBoard.Item item){return item.eventDate.isEmpty()?item.due:item.eventDate;}
    private String formal(LocalDate d,String format){return d.format(DateTimeFormatter.ofPattern(format,RU));}
    private void heading(LinearLayout card,String name,String link,Runnable click){
        LinearLayout row=ui.row();
        ui.grow(row,ui.line(name,16,ui.INK,true));
        TextView more=ui.button(link,ui.TEAL,ui.PAPER,click);ui.pad(more,4,0);more.setMinHeight(ui.dp(36));more.setTextSize(13);
        row.addView(more);card.addView(row);
    }
    private void stat(LinearLayout row,String label,int value,int fg,int bg,Runnable action){
        LinearLayout block=ui.column();block.setBackground(ui.shape(bg,13));ui.pad(block,11,10);
        block.addView(ui.line(Integer.toString(value),23,fg,true));
        TextView name=ui.line(label,12,fg,true);name.setAutoSizeTextTypeUniformWithConfiguration(9,12,1,2);
        block.addView(name);block.setOnClickListener(v->action.run());ui.grow(row,block);
    }
    void show(){
        LinearLayout form=ui.scrollPanel();
        LinearLayout head=ui.row();form.addView(head);
        TextView date=ui.line(formal(today,"d MMMM, EEEE"),18,ui.INK,true);
        ui.grow(head,date);
        head.addView(ui.actionIcon(R.drawable.ic_calendar,"Открыть календарь",ui.TEAL,()->calendar.accept(today)));
        LinearLayout metrics=ui.row();form.addView(metrics);
        stat(metrics,"Непрочитано",unread,ui.BLUE,ui.PALE_BLUE,()->filter.accept(1));ui.gap(metrics,6);
        stat(metrics,"На проверку",counts[0],ui.TEAL,ui.LIGHT_TEAL,()->boardFilter.accept(4));ui.gap(metrics,6);
        stat(metrics,"Просрочено",late,ui.AMBER,ui.PALE_AMBER,()->boardFilter.accept(2));
        ui.gap(form,11);
        boolean wide=ui.getResources().getConfiguration().screenWidthDp>=680;
        LinearLayout left=form,right=form;
        if(wide){LinearLayout split=ui.row();split.setGravity(Gravity.TOP);form.addView(split);
            left=ui.column();right=ui.column();ui.grow(split,left);ui.gap(split,12);ui.grow(split,right);}
        LinearLayout flow=ui.card(left);heading(flow,"Поток писем","В почту  →",mail);
        int a=0,b=0;for(int n:in)a+=n;for(int n:out)b+=n;
        LinearLayout keys=ui.row();flow.addView(keys);
        keys.addView(ui.line("●  Входящие  "+a,13,ui.TEAL,true));ui.gap(keys,16);
        keys.addView(ui.line("●  Исходящие  "+b,13,ui.BLUE,true));
        TextView selected=ui.line("",12,ui.MUTED,true);selected.setGravity(Gravity.CENTER);
        flow.addView(new Plot(false,selected),-1,ui.dp(130));flow.addView(selected);
        ui.gap(left,11);
        LinearLayout kinds=ui.card(left);heading(kinds,"Открытые задачи","На доску  →",tasks);
        LinearLayout legend=ui.row();kinds.addView(legend);
        Plot wheel=new Plot(true,null);wheel.setOnClickListener(v->tasks.run());
        legend.addView(wheel,ui.dp(112),ui.dp(110));ui.gap(legend,13);
        LinearLayout types=ui.column();ui.grow(legend,types);
        int[] colors={ui.TEAL,ui.BLUE,ui.AMBER};String[] names={"На проверку","Встречи","Прочие"};
        for(int i=0;i<3;i++){
            LinearLayout type=ui.row();ui.grow(type,ui.line("●  "+names[i],13,colors[i],true));
            type.addView(ui.line(""+counts[i],14,ui.INK,true));ui.pad(type,0,6);types.addView(type);
        }
        if(!wide)ui.gap(right,11);
        LinearLayout agenda=ui.card(right);
        List<TaskBoard.Item> next=new ArrayList<>();
        for(TaskBoard.Item item:active)if(date(item).compareTo(today.toString())>=0)next.add(item);
        heading(agenda,"Ближайшие","Календарь  →",()->calendar.accept(today));
        if(next.isEmpty())agenda.addView(ui.label("Пока нет назначенных встреч и сроков",14,ui.MUTED,false));
        for(int i=0;i<Math.min(3,next.size());i++)event(agenda,next.get(i));
        ui.gap(right,11);
        LinearLayout recent=ui.card(right);heading(recent,"Последние письма","В почту  →",mail);
        if(latest.isEmpty())recent.addView(ui.label("Здесь появятся новые входящие письма",14,ui.MUTED,false));
        for(JSONObject msg:latest){
            LinearLayout block=ui.column();ui.pad(block,0,10);ui.divider(recent);recent.addView(block);
            LinearLayout top=ui.row();block.addView(top);
            String who=TaskModel.first(msg.optString("contractor"),msg.optString("originalSender"),msg.optString("from"));
            ui.grow(top,ui.line((msg.optBoolean("seen")?"":"●  ")+who,14,ui.TEAL,true));
            top.addView(ui.line(Instant.ofEpochMilli(msg.optLong("timestamp")).atZone(MSK).format(
                DateTimeFormatter.ofPattern("dd.MM  HH:mm",RU)),12,ui.MUTED,true));
            block.addView(ui.line(msg.optString("subject"),14,ui.INK,!msg.optBoolean("seen")));
            block.setOnClickListener(v->letter.accept(msg));
        }
    }
    private void event(LinearLayout box,TaskBoard.Item item){
        ui.divider(box);LinearLayout row=ui.row();box.addView(row);ui.pad(row,0,10);
        String tag=date(item);
        try {tag=today.toString().equals(tag)?"Сегодня":LocalDate.parse(tag).format(DAY);}catch(Exception ignored){}
        LinearLayout stamp=ui.column();stamp.addView(ui.line(tag,13,ui.TEAL,true));
        if(!item.time.isEmpty())stamp.addView(ui.line(item.time,15,ui.INK,true));
        row.addView(stamp,ui.dp(74),-2);
        LinearLayout details=ui.column();ui.grow(row,details);
        TextView title=ui.label(item.title,15,ui.INK,true);title.setMaxLines(2);title.setEllipsize(TextUtils.TruncateAt.END);details.addView(title);
        details.addView(ui.line(item.kind+(item.project.isEmpty()||"Без объекта".equals(item.project)?"":"  ·  "+item.project),13,ui.MUTED,false));
        row.setOnClickListener(v->board.open(item));
    }
    void calendar(LocalDate selected){
        LinearLayout form=ui.scrollPanel(),grid=ui.card(form),head=ui.row();
        grid.addView(head);
        head.addView(ui.actionIcon(R.drawable.ic_back,"Предыдущий месяц",ui.TEAL,()->calendar.accept(selected.minusMonths(1))));
        TextView name=ui.line(formal(selected,"LLLL yyyy"),18,ui.INK,true);name.setGravity(Gravity.CENTER);ui.grow(head,name);
        head.addView(ui.actionIcon(R.drawable.ic_next,"Следующий месяц",ui.TEAL,()->calendar.accept(selected.plusMonths(1))));
        LinearLayout week=ui.row();grid.addView(week);
        for(String d:new String[]{"Пн","Вт","Ср","Чт","Пт","Сб","Вс"}){
            TextView label=ui.line(d,12,ui.MUTED,true);label.setGravity(Gravity.CENTER);ui.grow(week,label);
        }
        Map<String,Integer> byDay=new HashMap<>();
        for(TaskBoard.Item item:active)byDay.put(date(item),byDay.getOrDefault(date(item),0)+1);
        LocalDate first=selected.withDayOfMonth(1);
        LocalDate start=first.minusDays(first.getDayOfWeek().getValue()-1);
        for(int r=0;r<6 && !start.plusWeeks(r).isAfter(first.plusMonths(1).minusDays(1));r++){
            LinearLayout line=ui.row();grid.addView(line);
            for(int j=0;j<7;j++){
                LocalDate day=start.plusDays(r*7+j);
                boolean chosen=day.equals(selected),marked=byDay.containsKey(day.toString());
                int fg=chosen?ui.PRIMARY_TEXT:day.getMonth()!=selected.getMonth()?ui.MUTED:marked?ui.TEAL:ui.INK;
                TextView cell=ui.button(day.getDayOfMonth()+(marked?"\n•":""),fg,chosen?ui.TEAL:day.equals(today)?ui.LIGHT_TEAL:ui.PAPER,()->calendar.accept(day));
                cell.setContentDescription(formal(day,"dd MMMM")+" · задач "+byDay.getOrDefault(day.toString(),0));
                ui.pad(cell,0,0);cell.setMinHeight(ui.dp(42));ui.grow(line,cell);
            }
        }
        ui.gap(form,12);
        LinearLayout box=ui.card(form);heading(box,formal(selected,"d MMMM"),"Обзор дня",daily);
        int n=0;for(TaskBoard.Item item:active)if(date(item).equals(selected.toString())){event(box,item);n++;}
        if(n==0)box.addView(ui.label("Нет встреч и сроков на этот день",14,ui.MUTED,false));
    }
    private final class Plot extends View {
        final boolean wheel;
        final TextView label;
        final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
        float fraction=1;int chosen=6;
        ValueAnimator animator;
        Plot(boolean circle,TextView label){
            super(ui);wheel=circle;this.label=label;
            setContentDescription(wheel?"Открытые задачи · "+active.size():"Поток входящих и исходящих писем за неделю");
            if(!circle){setClickable(true);select(6);}
        }
        protected void onAttachedToWindow(){
            super.onAttachedToWindow();
            if(ValueAnimator.areAnimatorsEnabled()){
                animator=ValueAnimator.ofFloat(0f,1f);animator.setDuration(370);
                animator.addUpdateListener(a->{fraction=(Float)a.getAnimatedValue();invalidate();});animator.start();
            }
        }
        protected void onDetachedFromWindow(){if(animator!=null)animator.cancel();super.onDetachedFromWindow();}
        void select(int day){
            chosen=day;label.setText(today.minusDays(6-day).format(DAY)+"    Входящие "+in[day]+"    Исходящие "+out[day]);invalidate();
        }
        public boolean onTouchEvent(MotionEvent e){
            if(!wheel && e.getActionMasked()==MotionEvent.ACTION_UP)select(Math.min(6,Math.max(0,(int)(7*e.getX()/Math.max(1,getWidth())))));
            return super.onTouchEvent(e);
        }
        protected void onDraw(Canvas c){
            float w=getWidth(),h=getHeight(),unit=ui.dp(10)/10f;
            paint.setTextAlign(Paint.Align.CENTER);paint.setStyle(Paint.Style.FILL);
            if(wheel){
                float x=w/2,y=h/2,r=Math.min(x,y)-unit*9;
                paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(unit*10);paint.setColor(ui.LINE);c.drawCircle(x,y,r,paint);
                int[] tones={ui.TEAL,ui.BLUE,ui.AMBER};float start=-90;
                for(int i=0;i<3 && active.size()>0;i++){
                    float sweep=360f*counts[i]/active.size();paint.setColor(tones[i]);
                    c.drawArc(x-r,y-r,x+r,y+r,start,Math.max(sweep-Math.min(sweep*.2f,3),0)*fraction,false,paint);start+=sweep;
                }
                paint.setStyle(Paint.Style.FILL);paint.setColor(ui.INK);paint.setTextSize(23*unit);paint.setFakeBoldText(true);
                c.drawText(""+active.size(),x,y+3*unit,paint);
                paint.setFakeBoldText(false);paint.setColor(ui.MUTED);paint.setTextSize(12*unit);c.drawText("всего",x,y+20*unit,paint);return;
            }
            int max=1;for(int i=0;i<7;i++)max=Math.max(max,Math.max(in[i],out[i]));
            float step=w/7,base=h-24*unit,bar=Math.min(11*unit,step*.26f);
            paint.setStrokeWidth(unit);paint.setColor(ui.LINE);
            for(int j=0;j<=2;j++){float y=base-(base-16*unit)*j/2;c.drawLine(0,y,w,y,paint);}
            paint.setTextSize(11*unit);
            for(int i=0;i<7;i++){
                float center=step*(i+.5f);
                if(chosen==i){paint.setColor(ui.LIGHT_TEAL);c.drawRoundRect(center-step*.46f,unit*6,center+step*.46f,h,8*unit,8*unit,paint);}
                for(int j=0;j<2;j++){
                    int qty=(j==0?in:out)[i];if(qty<1)continue;
                    float left=center+(j==0?-bar-unit:unit),top=base-(base-17*unit)*qty/max*fraction;
                    paint.setColor(j==0?ui.TEAL:ui.BLUE);c.drawRoundRect(left,top,left+bar,base,3*unit,3*unit,paint);
                }
                paint.setColor(i==chosen?ui.TEAL:ui.MUTED);paint.setFakeBoldText(i==chosen);
                c.drawText(formal(today.minusDays(6-i),"EE"),center,h-7*unit,paint);
            }
        }
    }
}
