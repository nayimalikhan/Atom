package app.atom.tablet;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.HashSet;
import java.util.Set;

/**
 * Rings for reminders on the tablet itself. Atom's page hands over the open ones, and Android's alarm clock does the rest,
 * also while the app is closed or the Mac sleeps. The words stay in Android's memory and are never written to a file here.
 */
public final class Reminders extends BroadcastReceiver {
    private static final String CHANNEL = "reminders";
    private static final int MOST = 100;

    /** Makes the tablet's alarms match this list. True when at least one is still to come. */
    static boolean plan(Context context, String list) {
        SharedPreferences file = context.getSharedPreferences("alarms", Context.MODE_PRIVATE);
        Set<String> before = file.getStringSet("ids", new HashSet<>()), open = new HashSet<>();
        AlarmManager clock = context.getSystemService(AlarmManager.class);
        boolean any = false;
        try {
            JSONArray items = new JSONArray(list);
            for (int n = 0; n < Math.min(items.length(), MOST); n++) {
                JSONObject item = items.getJSONObject(n);
                int id = item.getInt("id");
                long at = (long) (item.getDouble("at") * 1000);
                open.add(String.valueOf(id));
                if (at <= System.currentTimeMillis()) continue; // it has rung, or is about to
                PendingIntent ring = ring(context, id, item.getString("text"), PendingIntent.FLAG_UPDATE_CURRENT);
                if (Build.VERSION.SDK_INT < 31 || clock.canScheduleExactAlarms()) clock.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, ring);
                else clock.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, ring);
                any = true;
            }
        } catch (JSONException e) {
            return false;
        }
        for (String id : before) {
            if (open.contains(id)) continue; // the others are done or gone
            PendingIntent ring = ring(context, Integer.parseInt(id), "", PendingIntent.FLAG_NO_CREATE);
            if (ring != null) {
                clock.cancel(ring);
                ring.cancel();
            }
            context.getSystemService(NotificationManager.class).cancel(Integer.parseInt(id));
        }
        file.edit().putStringSet("ids", open).apply();
        return any;
    }

    private static PendingIntent ring(Context context, int id, String text, int how) {
        Intent intent = new Intent(context, Reminders.class).putExtra("id", id).putExtra("text", text);
        return PendingIntent.getBroadcast(context, id, intent, how | PendingIntent.FLAG_IMMUTABLE);
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        NotificationManager notes = context.getSystemService(NotificationManager.class);
        notes.createNotificationChannel(new NotificationChannel(CHANNEL, "Reminders", NotificationManager.IMPORTANCE_HIGH));
        int id = intent.getIntExtra("id", 0);
        String text = intent.getStringExtra("text");
        notes.notify(id, new Notification.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.icon_note)
                .setContentTitle("Reminder")
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setCategory(Notification.CATEGORY_REMINDER)
                .setContentIntent(PendingIntent.getActivity(context, 0, new Intent(context, Home.class), PendingIntent.FLAG_IMMUTABLE))
                .setAutoCancel(true)
                .build());
    }
}
