package ru.mailpilot.personal;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Build;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Platform widgets shared by the phone's mail, reader and composer screens. */
abstract class MailLayout extends Activity {
    int NAVY, INK, MUTED, TEAL, LIGHT_TEAL, PAPER, CANVAS, LINE;
    int UNREAD, BLUE, PALE_BLUE, AMBER, PALE_AMBER, BRAND, PRIMARY_TEXT;
    boolean dark;
    PhoneTheme palette;
    void choosePalette(String key) {
        palette=PhoneTheme.find(key);
        dark="graphite".equals(palette.key);
        setTheme(dark?android.R.style.Theme_Material_NoActionBar:android.R.style.Theme_Material_Light_NoActionBar);
        int[] c=palette.colors;
        CANVAS=c[0]; PAPER=c[1]; NAVY=c[2]; BRAND=c[3];
        INK=c[4]; MUTED=c[5]; LINE=c[6]; TEAL=c[7]; LIGHT_TEAL=c[8];
        UNREAD=c[9]; BLUE=c[10]; PALE_BLUE=c[11]; AMBER=c[12]; PALE_AMBER=c[13]; PRIMARY_TEXT=c[14];
    }
    void savePalette(String key) {
        android.content.SharedPreferences.Editor prefs=getSharedPreferences("appearance",0).edit();
        prefs.putString("palette",key);
        if (!key.equals("graphite")) prefs.putString("day",key);
        prefs.apply();
        choosePalette(key);
    }
    android.graphics.drawable.Drawable icon(int id,int color,int size) {
        android.graphics.drawable.Drawable d=getDrawable(id).mutate();
        d.setTint(color);
        d.setBounds(0,0,dp(size),dp(size));
        return d;
    }
    TextView actionIcon(int res,String name,int color,Runnable click) {
        TextView v=button("",color,Color.TRANSPARENT,click);
        v.setContentDescription(name);
        v.setCompoundDrawables(icon(res,color,22),null,null,null);
        pad(v,11,0); v.setWidth(dp(44)); v.setMinHeight(dp(44));
        return v;
    }
    TextView line(String text,float size,int color,boolean bold) {
        TextView v=label(text,size,color,bold);
        v.setSingleLine(true); v.setEllipsize(android.text.TextUtils.TruncateAt.END);
        return v;
    }
    TextView chip(String title,boolean active,Runnable click) {
        TextView v=button(title,active?PRIMARY_TEXT:MUTED,active?TEAL:PAPER,click);
        v.setMinHeight(dp(38)); v.setTextSize(13); v.setSelected(active);
        return v;
    }
    LinearLayout strip(LinearLayout parent) {
        android.widget.HorizontalScrollView scroller=new android.widget.HorizontalScrollView(this);
        scroller.setHorizontalScrollBarEnabled(false);
        LinearLayout items=row(); pad(items,12,6);
        scroller.addView(items,WRAP,WRAP); parent.addView(scroller,FILL,WRAP);
        return items;
    }
    TextView badge(String text,int fg,int bg) {
        TextView v=line(text,12,fg,true); v.setBackground(shape(bg,6));pad(v,7,3);return v;
    }
    void section(LinearLayout parent,String text) {
        TextView label=label(text,17,INK,true);
        label.setPadding(dp(2),dp(17),0,dp(9));
        parent.addView(label);
    }
    GradientDrawable border(int color,int radius) {
        GradientDrawable bg=shape(color,radius); bg.setStroke(dp(1),LINE);return bg;
    }
    void appear(View v) {
        if (!android.animation.ValueAnimator.areAnimatorsEnabled()) return;
        v.setAlpha(.45f); v.setTranslationY(dp(5));
        v.animate().alpha(1f).translationY(0).setDuration(155).start();
    }
    static final int WRAP = -2, FILL = -1;
    LinearLayout root, toolbar, panel, nav;

    int dp(float n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    void pad(View view, int x, int y) {
        view.setPadding(dp(x), dp(y), dp(x), dp(y));
    }

    LinearLayout column() {
        LinearLayout view = new LinearLayout(this);
        view.setOrientation(LinearLayout.VERTICAL);
        return view;
    }

    LinearLayout row() {
        LinearLayout view = new LinearLayout(this);
        view.setGravity(Gravity.CENTER_VERTICAL);
        return view;
    }

    TextView label(String value, float size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }

    GradientDrawable shape(int color, int radius) {
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(color);
        bg.setCornerRadius(dp(radius));
        return bg;
    }

    TextView button(String value, int fg, int bg, Runnable action) {
        TextView view = label(value, 14, bg==TEAL && (fg==Color.WHITE || fg==PAPER)?PRIMARY_TEXT:fg, true);
        pad(view, 12, 5);
        view.setGravity(Gravity.CENTER);
        view.setMinHeight(dp(48));
        view.setBackground(new RippleDrawable(ColorStateList.valueOf(0x338aa4a9), shape(bg, 10), null));
        view.setFocusable(true);
        view.setOnClickListener(v -> action.run());
        return view;
    }

    EditText input(String hint, String value, int type, boolean multiline) {
        EditText edit = new EditText(this);
        edit.setSingleLine(!multiline);
        edit.setInputType(type);
        edit.setTextSize(16);
        edit.setTextColor(INK);
        edit.setHintTextColor(MUTED);
        edit.setHint(hint);
        edit.setBackground(border(PAPER,11)); pad(edit,12,8);
        edit.setHighlightColor(LIGHT_TEAL);
        edit.setText(value);
        edit.setMinHeight(dp(48));
        return edit;
    }

    void grow(LinearLayout parent, View child) {
        boolean vertical = parent.getOrientation() == LinearLayout.VERTICAL;
        parent.addView(child, new LinearLayout.LayoutParams(vertical ? FILL : 0, vertical ? 0 : WRAP, 1f));
    }

    void gap(LinearLayout parent, int size) {
        boolean vertical = parent.getOrientation() == LinearLayout.VERTICAL;
        parent.addView(new View(this), vertical ? 1 : dp(size), vertical ? dp(size) : 1);
    }

    void divider(LinearLayout parent) {
        View rule = new View(this);
        rule.setBackgroundColor(LINE);
        parent.addView(rule, FILL, dp(1));
    }

    void shell(String title, boolean back, String actionName, Runnable action) {
        getWindow().setStatusBarColor(NAVY);
        getWindow().setNavigationBarColor(NAVY);
        root = column();
        root.setFocusableInTouchMode(true);
        root.setBackgroundColor(NAVY);
        if (Build.VERSION.SDK_INT >= 35) {
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((view, insets) -> {
                android.graphics.Insets safe = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                view.setPadding(safe.left, safe.top, safe.right, safe.bottom);
                return WindowInsets.CONSUMED;
            });
        }
        setContentView(root);
        if (Build.VERSION.SDK_INT >= 30 && getWindow().getInsetsController() != null) {
            getWindow().getInsetsController().setSystemBarsAppearance(0,
                    WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
        }
        if (Build.VERSION.SDK_INT >= 35) root.requestApplyInsets();
        toolbar = row();
        toolbar.setBackgroundColor(NAVY);
        pad(toolbar, 8, 4);
        root.addView(toolbar, FILL, WRAP);
        if (back) toolbar.addView(actionIcon(R.drawable.ic_back,"Назад",Color.WHITE,this::onBackPressed));
        else {
            android.widget.ImageView logo=new android.widget.ImageView(this);
            logo.setImageResource(R.drawable.mailpilot);
            toolbar.addView(logo,dp(32),dp(32));
        }
        TextView heading = line(title,20,Color.WHITE,true);
        if (android.os.Build.VERSION.SDK_INT >= 28) heading.setAccessibilityHeading(true);
        pad(heading,8,6);
        grow(toolbar,heading);
        if (action!=null) {
            if ("Обновить".equals(actionName)) toolbar.addView(actionIcon(R.drawable.ic_sync,actionName,Color.WHITE,action));
            else {
                TextView v=button(actionName,NAVY,BRAND,action);v.setMinHeight(dp(39));toolbar.addView(v);
            }
        }
        toolbar.setMinimumHeight(dp(56));
        panel = column();
        panel.setBackgroundColor(CANVAS);
        grow(root, panel);
        nav = row();
        nav.setBackgroundColor(PAPER);
    }

    LinearLayout scrollPanel() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        grow(panel, scroll);
        LinearLayout form = column();
        pad(form, 13, 12);
        scroll.addView(form, FILL, WRAP);
        return form;
    }

    LinearLayout card(LinearLayout parent) {
        LinearLayout block = column();
        block.setBackground(border(PAPER, 16));
        pad(block, 14, 12);
        parent.addView(block, FILL, WRAP);
        return block;
    }

    void detail(LinearLayout block, String name, String value) {
        if (value == null || value.trim().isEmpty()) return;
        block.addView(label(name, 13, MUTED, true));
        TextView text = label(value, 16, INK, false);
        text.setTextIsSelectable(true); text.setTextColor(INK);
        block.addView(text);
        gap(block, 10);
    }

    ColorDrawable ruleDrawable() {
        return new ColorDrawable(LINE);
    }
}
