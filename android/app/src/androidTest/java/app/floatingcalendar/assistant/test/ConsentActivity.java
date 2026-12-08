package app.floatingcalendar.assistant.test;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;

/** Stands in for Google's sign-in screen; agrees at once. In Java: it runs in the test app, which has no Kotlin library. */
public class ConsentActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setResult(RESULT_OK, new Intent().putExtra("agreed", true));
        finish();
    }
}
