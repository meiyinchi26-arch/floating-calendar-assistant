package app.floatingcalendar.assistant

import android.content.Context
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate

/** One event as read from the text. Field names are those of core/models/calendar_event.py. */
data class ParsedEvent(
    val title: String,
    val date: LocalDate?,
    val startTime: String?,
    val endTime: String?,
    val allDay: Boolean,
    val location: String?,
    val guests: List<String>,
    val ambiguous: Set<String>,
    val defaulted: Set<String>,
    val warnings: List<String>,
)

/** Calls the shared Python code (core/api.py). Everything happens on the phone. */
object Parser {
    private val lock = Mutex()

    suspend fun parse(context: Context, text: String): List<ParsedEvent> = withContext(Dispatchers.Default) {
        lock.withLock {
            if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
            val json = Python.getInstance().getModule("core.api").callAttr("parse", text).toString()
            val events = JSONArray(json)
            List(events.length()) { toEvent(events.getJSONObject(it)) }
        }
    }

    private fun toEvent(o: JSONObject) = ParsedEvent(
        title = o.getString("title"),
        date = o.text("date")?.let(LocalDate::parse),
        startTime = o.text("start_time"),
        endTime = o.text("end_time"),
        allDay = o.getBoolean("is_all_day"),
        location = o.text("location"),
        guests = o.strings("attendees"),
        ambiguous = o.strings("ambiguous_fields").toSet(),
        defaulted = o.strings("defaulted_fields").toSet(),
        warnings = (o.strings("warnings") + o.getJSONObject("validation").strings("warnings")).distinct(),
    )

    private fun JSONObject.text(key: String): String? = if (isNull(key)) null else getString(key)

    private fun JSONObject.strings(key: String): List<String> =
        getJSONArray(key).let { a -> List(a.length()) { a.getString(it) } }
}
