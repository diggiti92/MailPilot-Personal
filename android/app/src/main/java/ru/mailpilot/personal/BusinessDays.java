package ru.mailpilot.personal;

import java.time.DayOfWeek;
import java.time.LocalDate;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

/** Production calendar used by the desktop edition. Receipt counts as working day one. */
final class BusinessDays {
    private BusinessDays() {}

    private static final Set<String> EXTRA_DAYS_OFF = new HashSet<>(Arrays.asList(
            "2025-05-02","2025-05-08","2025-06-13","2025-11-03","2025-12-31",
            "2026-01-09","2026-12-31","2027-02-22","2027-05-03","2027-05-10",
            "2027-06-14","2027-11-05","2027-12-31"));
    private static final Set<String> EXTRA_WORKDAYS = new HashSet<>(Arrays.asList("2025-11-01","2027-02-20"));

    private static boolean holiday(LocalDate date) {
        int day=date.getDayOfMonth();
        switch(date.getMonthValue()) {
            case 1: return day<=8;
            case 2: return day==23;
            case 3: return day==8;
            case 5: return day==1 || day==9;
            case 6: return day==12;
            case 11: return day==4;
            default: return false;
        }
    }
    private static boolean working(LocalDate date) {
        if (EXTRA_WORKDAYS.contains(date.toString())) return true;
        if (date.getDayOfWeek().getValue()>5 || holiday(date) || EXTRA_DAYS_OFF.contains(date.toString())) return false;
        return date.getDayOfWeek()!=DayOfWeek.MONDAY || date.getMonthValue()==1
                || !holiday(date.minusDays(1)) && !holiday(date.minusDays(2));
    }
    static String fifth(LocalDate date) {
        int remaining=5;
        while (date.getYear()>=2025 && date.getYear()<=2027) {
            if (working(date) && --remaining==0) return date.toString();
            date=date.plusDays(1);
        }
        return "";
    }
}
