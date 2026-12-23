package ru.mailpilot.personal;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;

/** Non-exported. The package installer receives read access to one published APK URI. */
public final class UpdateProvider extends ContentProvider {
    static final String APK="application/vnd.android.package-archive";
    static Uri uri(ReleaseFeed item) {
        return Uri.parse("content://ru.mailpilot.personal.updates/"+item.hash+"/MailPilot-Android-"+item.version+".apk");
    }

    private File approved(Uri uri) {
        ReleaseFeed next=UpdateJob.available(getContext());
        if (next==null || !uri(next).equals(uri) || !UpdateJob.ready(getContext(),next)) return null;
        return UpdateJob.cache(getContext(),next);
    }

    @Override public boolean onCreate() { return true; }
    @Override public String getType(Uri uri) { return approved(uri)==null ? null : APK; }
    @Override public Cursor query(Uri uri, String[] projection, String sel, String[] args, String order) {
        String[] cols=projection!=null?projection:new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE};
        MatrixCursor cursor=new MatrixCursor(cols);
        File file=approved(uri);
        if (file!=null) {
            MatrixCursor.RowBuilder row=cursor.newRow();
            for(String col:cols) row.add(OpenableColumns.SIZE.equals(col)?file.length():
                OpenableColumns.DISPLAY_NAME.equals(col)?uri.getLastPathSegment():null);
        }
        return cursor;
    }
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
        File file=approved(uri);
        if (!"r".equals(mode) || file==null) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(file,ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override public Uri insert(Uri uri,ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri,ContentValues values,String selection,String[] args) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri,String selection,String[] args) { throw new UnsupportedOperationException(); }
}
