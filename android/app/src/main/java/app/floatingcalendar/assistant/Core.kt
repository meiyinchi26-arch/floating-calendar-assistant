package app.floatingcalendar.assistant

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.time.LocalDate
import java.time.LocalTime

/** What the validation says about a draft. Field names are the keys of core/models/calendar_event.py. */
data class Check(val valid: Boolean, val errors: List<String>, val warnings: List<String>, val invalidFields: Set<String>)

/** One event while the user is editing it ("draft" in core/api.py). */
data class Draft(
    val key: Int,
    val title: String = "",
    val date: LocalDate? = null,
    val start: LocalTime? = null,
    val end: LocalTime? = null,
    val allDay: Boolean = false,
    val location: String = "",
    val guests: String = "",
    val invite: Boolean = true,
    val description: String = "",
    val reminder: Int = 10,
    val colorId: String = "",
    val confidence: Double = 0.0,
    val ambiguous: Set<String> = emptySet(),
    val defaulted: Set<String> = emptySet(),
    val warnings: List<String> = emptyList(),
    val acknowledged: Boolean = false,
) {
    // Editing a field makes it the user's own value: it is no longer a guess or a default (as in the Windows app).
    fun withDate(value: LocalDate) = copy(date = value, ambiguous = ambiguous - "date")

    fun withStart(value: LocalTime) = copy(start = value, ambiguous = ambiguous - "start_time").followStart()

    fun withEnd(value: LocalTime) =
        copy(end = value, ambiguous = ambiguous - "end_time", defaulted = defaulted - "end_time")

    fun withAllDay(value: Boolean) = copy(allDay = value, ambiguous = ambiguous - "start_time").followStart()

    fun withLocation(value: String) = copy(location = value, ambiguous = ambiguous - "location")

    fun withGuests(value: String) = copy(guests = value, ambiguous = ambiguous - "attendees")

    /** The end time follows the start as long as it is only a default. */
    private fun followStart(): Draft {
        if (allDay || start == null || (end != null && "end_time" !in defaulted)) return this
        val next = start.plusMinutes(DEFAULT_DURATION_MINUTES)
        return if (next > start) {
            copy(end = next, defaulted = defaulted + "end_time")
        } else {
            copy(end = null, defaulted = defaulted - "end_time") // it would pass midnight
        }
    }

    fun toJson(): JSONObject = JSONObject()
        .put("title", title)
        .put("date", date?.toString() ?: JSONObject.NULL)
        .put("start_time", start?.toString() ?: JSONObject.NULL)
        .put("end_time", end?.toString() ?: JSONObject.NULL)
        .put("is_all_day", allDay)
        .put("location", location)
        .put("guests_text", guests)
        .put("send_invitations", invite)
        .put("description", description)
        .put("reminder_minutes", reminder)
        .put("color_id", colorId)
        .put("confidence", confidence)
        .put("ambiguous_fields", JSONArray(ambiguous.toList()))
        .put("defaulted_fields", JSONArray(defaulted.toList()))
        .put("acknowledged", acknowledged)

    companion object {
        const val DEFAULT_DURATION_MINUTES = 60L // as in core/config.py
    }
}

data class GoogleCalendar(val id: String, val name: String, val primary: Boolean)

data class CalendarList(val calendars: List<GoogleCalendar>, val error: String, val needsSignIn: Boolean)

/** [status]: created, exists (an earlier attempt had worked), failed or skipped. */
data class CreateResult(
    val key: Int,
    val status: String,
    val link: String,
    val error: String,
    val needsSignIn: Boolean,
) {
    val done get() = status == "created" || status == "exists"
}

/** Calls the shared Python code (core/api.py). Text is read on the phone; only confirmed events go to Google. */
class Core(context: Context) {
    private val app = context.applicationContext
    private val settings = File(app.filesDir, "settings.json").path

    private suspend fun <T> call(
        on: CoroutineDispatcher,
        name: String,
        vararg args: Any,
        read: (PyObject?) -> T,
    ): T = withContext(on) {
        synchronized(Core::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        }
        read(Python.getInstance().getModule("core.api").callAttr(name, *args))
    }

    suspend fun parse(text: String): List<Pair<Draft, Check>> = call(Dispatchers.Default, "parse", text) { json ->
        JSONArray(json.toString()).objects()
            .mapIndexed { i, o -> toDraft(i, o) to toCheck(o.getJSONObject("validation")) }
    }

    suspend fun check(draft: Draft): Check =
        call(Dispatchers.Default, "check", draft.toJson().toString()) { toCheck(JSONObject(it.toString())) }

    suspend fun listCalendars(token: String): CalendarList = call(Dispatchers.IO, "list_calendars", token) { json ->
        val o = JSONObject(json.toString())
        val calendars = o.getJSONArray("calendars").objects()
            .map { GoogleCalendar(it.getString("id"), it.getString("name"), it.getBoolean("primary")) }
        CalendarList(calendars, o.getString("error"), o.getBoolean("needs_signin"))
    }

    suspend fun createEvents(token: String, drafts: List<Draft>, calendarId: String, nonce: String): List<CreateResult> {
        val items = JSONArray(drafts.map { JSONObject().put("key", it.key).put("draft", it.toJson()) })
        return call(Dispatchers.IO, "create_events", token, items.toString(), calendarId, nonce) { json ->
            JSONArray(json.toString()).objects().map {
                CreateResult(
                    it.getInt("key"), it.getString("status"), it.getString("link"), it.getString("error"),
                    it.getBoolean("needs_signin"),
                )
            }
        }
    }

    suspend fun chosenCalendar(): String = call(Dispatchers.IO, "get_calendar", settings) { it.toString() }

    suspend fun chooseCalendar(id: String) = call(Dispatchers.IO, "set_calendar", settings, id) { }

    private fun toDraft(key: Int, o: JSONObject) = Draft(
        key = key,
        title = o.getString("title"),
        date = o.text("date")?.let(LocalDate::parse),
        start = o.text("start_time")?.let(LocalTime::parse),
        end = o.text("end_time")?.let(LocalTime::parse),
        allDay = o.getBoolean("is_all_day"),
        location = o.text("location").orEmpty(),
        guests = o.strings("attendees").joinToString(", "),
        invite = o.getBoolean("send_invitations"),
        description = o.getString("description"),
        reminder = o.getInt("reminder_minutes"),
        colorId = o.getString("color_id"),
        confidence = o.getDouble("confidence"),
        ambiguous = o.strings("ambiguous_fields").toSet(),
        defaulted = o.strings("defaulted_fields").toSet(),
        warnings = o.strings("warnings"),
    )

    private fun toCheck(o: JSONObject) =
        Check(o.getBoolean("is_valid"), o.strings("errors"), o.strings("warnings"), o.strings("invalid_fields").toSet())
}

private fun JSONObject.text(key: String): String? = if (isNull(key)) null else getString(key)

private fun JSONObject.strings(key: String): List<String> =
    getJSONArray(key).let { a -> List(a.length()) { a.getString(it) } }

private fun JSONArray.objects(): List<JSONObject> = List(length()) { getJSONObject(it) }
