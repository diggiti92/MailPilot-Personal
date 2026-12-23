package ru.mailpilot.personal;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import java.util.UUID;

/** Only an immutable notification PendingIntent from this installation may open a letter directly. */
final class NotificationLink {
    private static final String TOKEN = "notification_access";

    private NotificationLink() {}

    static synchronized void authorize(Context context, Intent intent) {
        SharedPreferences prefs = context.getSharedPreferences("notification_links", Context.MODE_PRIVATE);
        String value = prefs.getString(TOKEN, null);
        if (value == null) {
            value = UUID.randomUUID().toString();
            prefs.edit().putString(TOKEN, value).apply();
        }
        intent.putExtra(TOKEN, value);
    }

    static boolean valid(Context context, Intent intent) {
        if (intent == null || !intent.hasExtra("id")) return false;
        String expected = context.getSharedPreferences("notification_links", Context.MODE_PRIVATE).getString(TOKEN, null);
        return expected != null && expected.equals(intent.getStringExtra(TOKEN));
    }

    static void consume(Intent intent) {
        intent.removeExtra("id");
        intent.removeExtra(TOKEN);
    }
}
