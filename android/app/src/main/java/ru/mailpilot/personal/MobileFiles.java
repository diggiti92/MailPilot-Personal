package ru.mailpilot.personal;

import android.app.Activity;
import android.content.*;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.*;
import android.os.storage.StorageManager;
import android.provider.OpenableColumns;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.UUID;

/** Seekable read-only streams backed by RAM. No mail files in Downloads or cache. */
public final class MobileFiles extends ContentProvider {
    private static final LinkedHashMap<String, FileItem> shared = new LinkedHashMap<>();
    private static Handler fileHandler;
    private static final class FileItem {
        final String name, type;
        final byte[] data;
        final long start = SystemClock.elapsedRealtime();
        FileItem(String n, String t, byte[] d) { name=n; type=t; data=d; }
    }
    private static synchronized Handler handler() {
        if (fileHandler == null) {
            HandlerThread thread = new HandlerThread("MailPilot file reader");
            thread.start();
            fileHandler = new Handler(thread.getLooper());
        }
        return fileHandler;
    }
    static ParcelFileDescriptor descriptor(Context ctx, byte[] data) throws IOException {
        return ctx.getSystemService(StorageManager.class).openProxyFileDescriptor(
            ParcelFileDescriptor.MODE_READ_ONLY, new ProxyFileDescriptorCallback() {
                @Override public long onGetSize() { return data.length; }
                @Override public int onRead(long offset, int size, byte[] out) {
                    if (offset < 0 || offset >= data.length) return 0;
                    int length = Math.min(size, data.length - (int)offset);
                    System.arraycopy(data, (int)offset, out, 0, length);
                    return length;
                }
                @Override public void onRelease() {}
            }, handler());
    }
    public static void open(Activity activity, byte[] data, String name, String type) {
        if (type == null || type.isEmpty() || type.equals("application/octet-stream")) {
            String ext = name.substring(name.lastIndexOf('.') + 1).toLowerCase(java.util.Locale.ROOT);
            type = android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
            if (type == null) type = "application/octet-stream";
        }
        String key = UUID.randomUUID().toString();
        synchronized (shared) {
            Iterator<FileItem> previous = shared.values().iterator();
            while (previous.hasNext()) if (SystemClock.elapsedRealtime() - previous.next().start > 600000) previous.remove();
            while (shared.size() >= 2) shared.remove(shared.keySet().iterator().next());
            shared.put(key, new FileItem(name,type,data));
        }
        new Handler(Looper.getMainLooper()).postDelayed(() -> { synchronized (shared) { shared.remove(key); } }, 600000);
        Uri uri = new Uri.Builder().scheme("content").authority("ru.mailpilot.personal.files").appendPath(key).appendPath(name).build();
        Intent view = new Intent(Intent.ACTION_VIEW).setDataAndType(uri,type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        view.setClipData(ClipData.newRawUri(name,uri));
        activity.startActivity(Intent.createChooser(view, "Открыть вложение"));
    }
    private FileItem item(Uri uri) {
        synchronized (shared) {
            return uri.getPathSegments().size() == 2 ? shared.get(uri.getPathSegments().get(0)) : null;
        }
    }
    @Override public boolean onCreate() { return true; }
    @Override public String getType(Uri uri) { FileItem f=item(uri); return f==null ? null : f.type; }
    @Override public Cursor query(Uri uri,String[] projection,String where,String[] args,String order) {
        String[] cols=projection==null ? new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE} : projection;
        MatrixCursor result=new MatrixCursor(cols); FileItem f=item(uri);
        if (f!=null) {
            MatrixCursor.RowBuilder row=result.newRow();
            for(String c:cols) row.add(OpenableColumns.DISPLAY_NAME.equals(c)?f.name:OpenableColumns.SIZE.equals(c)?f.data.length:null);
        }
        return result;
    }
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
        FileItem f=item(uri);
        if(f==null || !"r".equals(mode)) throw new FileNotFoundException("Откройте вложение ещё раз из письма");
        try { return descriptor(getContext(),f.data); }
        catch(IOException e) { throw new FileNotFoundException(e.getMessage()); }
    }
    @Override public Uri insert(Uri u,ContentValues v){throw new UnsupportedOperationException();}
    @Override public int update(Uri u,ContentValues v,String w,String[] a){throw new UnsupportedOperationException();}
    @Override public int delete(Uri u,String w,String[] a){throw new UnsupportedOperationException();}
}
