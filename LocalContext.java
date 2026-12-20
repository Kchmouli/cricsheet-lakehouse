import java.io.IOException;
import java.net.URI;
import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.fs.DelegateToFileSystem;
import com.globalmentor.apache.hadoop.fs.NakedLocalFileSystem;

// Route Hadoop FileContext through the same Windows adapter as regular file IO.
public final class LocalContext extends DelegateToFileSystem {
    public LocalContext(URI uri, Configuration conf) throws IOException, java.net.URISyntaxException {
        super(uri, new NakedLocalFileSystem(), conf, "file", false);
    }
    @Override public int getUriDefaultPort() { return -1; }
}
