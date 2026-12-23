package ru.mailpilot.personal;

import android.content.Context;
import android.graphics.*;
import android.graphics.pdf.PdfRenderer;
import android.os.Build;
import android.os.ParcelFileDescriptor;
import com.googlecode.tesseract.android.TessBaseAPI;
import java.io.*;
import java.nio.file.Files;
import java.util.Locale;

final class CoverReader {
    static final int MAX_BYTES = 8 * 1024 * 1024;
    static boolean isPdf(MailServer.Part p) {
        return "application/pdf".equalsIgnoreCase(p.type) || p.name.toLowerCase(Locale.ROOT).endsWith(".pdf");
    }
    static String text(Context context, byte[] bytes) throws Exception {
        StringBuilder pages = new StringBuilder();
        TessBaseAPI ocr = null;
        try (ParcelFileDescriptor fd = memoryPdf(context, bytes);
             PdfRenderer renderer = new PdfRenderer(fd)) {
            for (int i=0;i<Math.min(2,renderer.getPageCount());i++) {
                try (PdfRenderer.Page page = renderer.openPage(i)) {
                    StringBuilder content = new StringBuilder();
                    if (Build.VERSION.SDK_INT >= 35) {
                        for (android.graphics.pdf.content.PdfPageTextContent chunk: page.getTextContents()) content.append(chunk.getText()).append('\n');
                    }
                    if (content.toString().replaceAll("[^\\p{L}]", "").length() < 100 &&
                            Math.max(page.getWidth(),page.getHeight())<=1600) {
                        if (ocr == null) {
                            File dataDir = languageData(context);
                            ocr = new TessBaseAPI();
                            if (!ocr.init(dataDir.getPath(),"rus+eng")) throw new IOException("Не удалось открыть данные распознавания");
                        }
                        float scale=Math.min(2.1f,2200f/Math.max(page.getWidth(),page.getHeight()));
                        Bitmap image=Bitmap.createBitmap(Math.max(1,(int)(page.getWidth()*scale)),Math.max(1,(int)(page.getHeight()*scale)),Bitmap.Config.ARGB_8888);
                        try {
                            image.eraseColor(Color.WHITE); page.render(image,null,null,PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY);
                            ocr.setImage(image);
                            String scanned = ocr.getUTF8Text();
                            if (scanned!=null && scanned.trim().length()>content.length()) {
                                content.setLength(0); content.append(scanned);
                            }
                            ocr.clear();
                        } finally {image.recycle();}
                    }
                    pages.append(content).append('\n');
                }
            }
        } finally { if (ocr!=null) ocr.recycle(); }
        return pages.toString().trim();
    }

    // Some devices cannot mount a proxy descriptor. PdfRenderer requires random access.
    // A kernel memory file provides that without placing a document in the cache.
    // Used only by our renderer, never returned by the external file provider.
    private static ParcelFileDescriptor memoryPdf(Context context,byte[] bytes) throws IOException {
        try { return MobileFiles.descriptor(context,bytes); }
        catch(IOException unavailable) {
            if(Build.VERSION.SDK_INT<30) throw unavailable;
            try { return MemoryFile30.open(bytes); }
            catch(IOException | android.system.ErrnoException failure) {
                unavailable.addSuppressed(failure);
                throw unavailable;
            }
        }
    }
    private static final class MemoryFile30 {
        static ParcelFileDescriptor open(byte[] data) throws IOException,android.system.ErrnoException {
            FileDescriptor handle=android.system.Os.memfd_create("mailpilot-cover",android.system.OsConstants.MFD_CLOEXEC);
            try(FileOutputStream stream=new FileOutputStream(handle)){
                stream.write(data);
                stream.getChannel().position(0);
                return ParcelFileDescriptor.dup(handle);
            }finally{
                if(handle.valid())android.system.Os.close(handle);
            }
        }
    }

    private static synchronized File languageData(Context context) throws IOException {
        File root = new File(context.getNoBackupFilesDir(),"ocr");
        File languages = new File(root,"tessdata");
        if (!languages.isDirectory() && !languages.mkdirs()) throw new IOException("Нет места для модуля распознавания");
        for (String lang : new String[]{"rus","eng"}) {
            String name=lang+".traineddata";
            File dest=new File(languages,name);
            if (dest.isFile()) continue;
            File staging=File.createTempFile("lang-",".tmp",languages);
            try (InputStream in=context.getAssets().open("tessdata/"+name); OutputStream out=new FileOutputStream(staging)) {
                byte[] buffer=new byte[65536]; int count;
                while ((count=in.read(buffer))!=-1) out.write(buffer,0,count);
            } catch(IOException e) {staging.delete();throw e;}
            Files.move(staging.toPath(),dest.toPath(),java.nio.file.StandardCopyOption.ATOMIC_MOVE);
        }
        return root;
    }
}
