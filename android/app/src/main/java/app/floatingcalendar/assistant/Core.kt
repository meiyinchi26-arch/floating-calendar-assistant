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

/** The settings in core/storage/settings.py that the phone has. */
data class Prefs(
    val timezone: String,
    val duration: Int,
    val reminder: Int,
    val colorId: String,
    val calendarId: String = "primary",
    val timezones: List<String> = listOf(timezone),
    val checkConflicts: Boolean = true,
    val findSimilar: Boolean = true,
    val accounts: List<String> = emptyList(),
    val account: String = "", // the selected one; "" if there is none
    val calendarIds: Map<String, String> = emptyMap(), // the last calendar of each account
    val accountsKnown: Boolean = true, // false: maybe signed in with a version that did not write down the account
) {
    /** With another of the [accounts], and the calendar used last there. */
    fun with(email: String) = copy(account = email, calendarId = calendarIds[email] ?: "primary")

    /** Only what differs from [old] (the accounts are saved separately), so that two open screens do not undo each other's changes. */
    fun changesFrom(old: Prefs): JSONObject = JSONObject().apply {
        if (timezone != old.timezone) put("timezone", timezone)
        if (duration != old.duration) put("default_duration_minutes", duration)
        if (reminder != old.reminder) put("reminder_minutes", reminder)
        if (colorId != old.colorId) put("default_color_id", colorId)
        if (checkConflicts != old.checkConflicts) put("check_conflicts", checkConflicts)
        if (findSimilar != old.findSimilar) put("find_similar", findSimilar)
    }

    companion object {
        val DEFAULT = Prefs("Asia/Taipei", 60, 10, "") // as in core/config.py
    }
}

/** One event while the user is editing it ("draft" in core/api.py). */
data class Draft(
    val key: Int,
    val title: String = "",
    val date: LocalDate? = null,
    val endDate: LocalDate? = null, // the last day of an event over several days; null = the same day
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
    val defaultDuration: Int = Prefs.DEFAULT.duration,
    val movedFrom: Pair<String?, String?>? = null, // the old day and time, if the text says the event was moved
) {
    // Editing a field makes it the user's own value: it is no longer a guess or a default (as in the Windows app).
    val severalDays get() = date != null && endDate != null && endDate != date

    fun withDate(value: LocalDate) = copy(date = value, ambiguous = ambiguous - "date").followStart()

    /** Null, or the same day as [date], makes it an event within one day. */
    fun withEndDate(value: LocalDate?) =
        copy(endDate = value?.takeIf { it != date }, ambiguous = ambiguous - "date").followStart()

    fun withStart(value: LocalTime) = copy(start = value, ambiguous = ambiguous - "start_time").followStart()

    fun withEnd(value: LocalTime) =
        copy(end = value, ambiguous = ambiguous - "end_time", defaulted = defaulted - "end_time")

    fun withAllDay(value: Boolean) = copy(allDay = value, ambiguous = ambiguous - "start_time").followStart()

    fun withLocation(value: String) = copy(location = value, ambiguous = ambiguous - "location")

    fun withGuests(value: String) = copy(guests = value, ambiguous = ambiguous - "attendees")

    fun withReminder(value: Int) = copy(reminder = value, defaulted = defaulted - "reminder")

    /** The length to use while the end time is only a default. */
    fun withDefaultDuration(minutes: Int): Draft {
        val next = copy(defaultDuration = minutes)
        return if ("end_time" in defaulted && !severalDays) next.followStart() else next
    }

    /** Take over the guests and the color of [other]. Guests have to be checked again here (as in the Windows app). */
    fun withGuestsAndColorOf(other: Draft): Draft {
        val copied = copy(guests = other.guests, invite = other.invite, colorId = other.colorId)
        if (other.guests.isBlank()) return copied.copy(ambiguous = ambiguous - "attendees")
        return copied.copy(ambiguous = ambiguous + "attendees", acknowledged = false)
    }

    /** The end time follows the start as long as it is only a default. */
    private fun followStart(): Draft {
        if (allDay || start == null || (end != null && "end_time" !in defaulted)) return this
        // Over several days the default length would end on the first day: the user sets the end.
        if (severalDays) return copy(end = null, defaulted = defaulted - "end_time")
        val next = start.plusMinutes(defaultDuration.toLong())
        return if (next > start) {
            copy(end = next, defaulted = defaulted + "end_time")
        } else {
            copy(end = null, defaulted = defaulted - "end_time") // it would pass midnight
        }
    }

    fun toJson(): JSONObject = JSONObject()
        .put("title", title)
        .put("date", date?.toString() ?: JSONObject.NULL)
        .put("end_date", endDate?.toString() ?: JSONObject.NULL)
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
        .apply {
            movedFrom?.let { (day, time) ->
                put("moved_from", JSONArray().put(day ?: JSONObject.NULL).put(time ?: JSONObject.NULL))
            }
        }
}

data class GoogleCalendar(val id: String, val name: String, val primary: Boolean)

/** Something already at the same time as a draft: an event in one of the calendars, or another draft ([sameText]). */
data class Clash(
    val title: String,
    val calendar: String,
    val sameText: Boolean,
    val allDay: Boolean,
    val time: String,
    val eventId: String,
)

/** An event in the calendars that a draft may be a new time for (core/services/similar.py). */
data class Similar(
    val eventId: String,
    val calendarId: String,
    val etag: String, // it is changed only if it is still as it was read
    val title: String,
    val calendar: String,
    val allDay: Boolean,
    val time: String,
    val guests: Int,
    val recurring: Boolean,
    val editable: Boolean,
    val minutes: Int?, // its length; null for an all-day event
) {
    fun sameAs(other: Similar?) = other != null && eventId == other.eventId && calendarId == other.calendarId
}

/** The event that gets the time of a draft, and whether Google tells its guests. */
data class Move(val event: Similar, val notify: Boolean = false) {
    fun toJson(): JSONObject = JSONObject()
        .put("calendar_id", event.calendarId)
        .put("event_id", event.eventId)
        .put("etag", event.etag)
        .put("notify", notify)
        .put("minutes", event.minutes ?: JSONObject.NULL)
}

data class SimilarEvents(val byKey: Map<Int, List<Similar>>, val error: String, val needsSignIn: Boolean)

/** What overlaps each draft, by key; [unchecked] names the calendars that could not be read. */
data class Conflicts(
    val byKey: Map<Int, List<Clash>> = emptyMap(),
    val unchecked: List<String> = emptyList(),
    val error: String = "",
    val needsSignIn: Boolean = false,
)

data class CalendarList(val calendars: List<GoogleCalendar>, val error: String, val needsSignIn: Boolean)

/** [status]: created, moved (an event that was there), exists (an earlier attempt had worked), failed or skipped. */
data class CreateResult(
    val key: Int,
    val status: String,
    val link: String,
    val error: String,
    val needsSignIn: Boolean,
) {
    val done get() = status == "created" || status == "moved" || status == "exists"
}

/** Called by Python, on a background thread. */
fun interface OnResult {
    fun call(json: String)
}

/** Calls the shared Python code (core/api.py). Text is read on the phone; only confirmed events go to Google. */
class Core(context: Context) {
    private val app = context.applicationContext
    private val settings = File(app.filesDir, "settings.json").path

    private suspend fun <T> call(
        on: CoroutineDispatcher,
        name: String,
        vararg args: Any?,
        read: (PyObject?) -> T,
    ): T = withContext(on) {
        synchronized(Core::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        }
        read(Python.getInstance().getModule("core.api").callAttr(name, *args))
    }

    suspend fun parse(text: String, prefs: Prefs = Prefs.DEFAULT): List<Pair<Draft, Check>> = call(
        Dispatchers.Default, "parse", text, null, prefs.timezone, prefs.duration, prefs.reminder, prefs.colorId,
    ) { json ->
        JSONArray(json.toString()).objects().mapIndexed { i, o ->
            toDraft(i, o).copy(defaultDuration = prefs.duration) to toCheck(o.getJSONObject("validation"))
        }
    }

    suspend fun check(draft: Draft, prefs: Prefs = Prefs.DEFAULT): Check =
        call(Dispatchers.Default, "check", draft.toJson().toString(), prefs.timezone) { toCheck(JSONObject(it.toString())) }

    suspend fun listCalendars(token: String): CalendarList = call(Dispatchers.IO, "list_calendars", token) { json ->
        val o = JSONObject(json.toString())
        val calendars = o.getJSONArray("calendars").objects()
            .map { GoogleCalendar(it.getString("id"), it.getString("name"), it.getBoolean("primary")) }
        CalendarList(calendars, o.getString("error"), o.getBoolean("needs_signin"))
    }

    /** Read the user's calendars over the time the drafts take. Nothing is changed in Google. */
    suspend fun conflicts(token: String, drafts: List<Draft>, prefs: Prefs): Conflicts {
        val items = JSONArray(drafts.map { JSONObject().put("key", it.key).put("draft", it.toJson()) })
        return call(Dispatchers.IO, "conflicts", token, items.toString(), prefs.timezone, prefs.duration) { json ->
            val o = JSONObject(json.toString())
            val found = o.getJSONObject("conflicts")
            Conflicts(
                found.keys().asSequence().associate { key ->
                    key.toInt() to found.getJSONArray(key).objects().map {
                        Clash(
                            it.getString("title"), it.getString("calendar"), it.getBoolean("same_text"),
                            it.getBoolean("all_day"), it.getString("when"), it.getString("event_id"),
                        )
                    }
                },
                o.strings("unchecked"), o.getString("error"), o.getBoolean("needs_signin"),
            )
        }
    }

    /** Look for events the drafts may be a new time for. Nothing is changed in Google. */
    suspend fun similar(token: String, drafts: List<Draft>, prefs: Prefs): SimilarEvents {
        val items = JSONArray(drafts.map { JSONObject().put("key", it.key).put("draft", it.toJson()) })
        return call(Dispatchers.IO, "similar", token, items.toString(), prefs.timezone) { json ->
            val o = JSONObject(json.toString())
            val found = o.getJSONObject("similar")
            SimilarEvents(
                found.keys().asSequence().associate { key ->
                    key.toInt() to found.getJSONArray(key).objects().map {
                        Similar(
                            it.getString("event_id"), it.getString("calendar_id"), it.getString("etag"),
                            it.getString("title"), it.getString("calendar"), it.getBoolean("all_day"), it.getString("when"),
                            it.getInt("guests"), it.getBoolean("recurring"), it.getBoolean("editable"),
                            if (it.isNull("minutes")) null else it.getInt("minutes"),
                        )
                    }
                },
                o.getString("error"), o.getBoolean("needs_signin"),
            )
        }
    }

    /**
     * Create the drafts, or move the event in [moves] (by key) instead.
     * [onResult] gets each result as soon as it is known, on a background thread.
     */
    suspend fun createEvents(
        token: String,
        drafts: List<Draft>,
        prefs: Prefs,
        nonce: String,
        moves: Map<Int, Move>,
        onResult: (CreateResult) -> Unit,
    ): List<CreateResult> {
        val items = JSONArray(
            drafts.map { draft ->
                JSONObject().put("key", draft.key).put("draft", draft.toJson())
                    .apply { moves[draft.key]?.let { put("update", it.toJson()) } }
            }
        )
        val report = OnResult { onResult(toResult(JSONObject(it))) }
        return call(
            Dispatchers.IO, "create_events", token, items.toString(), prefs.calendarId, nonce, prefs.timezone, prefs.duration,
            report,
        ) { json -> JSONArray(json.toString()).objects().map(::toResult) }
    }

    suspend fun loadPrefs(): Prefs = call(Dispatchers.IO, "load_settings", settings, read = ::toPrefs)

    suspend fun addAccount(email: String): Prefs = call(Dispatchers.IO, "add_account", settings, email, read = ::toPrefs)

    suspend fun selectAccount(email: String): Prefs = call(Dispatchers.IO, "select_account", settings, email, read = ::toPrefs)

    suspend fun removeAccount(email: String): Prefs = call(Dispatchers.IO, "remove_account", settings, email, read = ::toPrefs)

    suspend fun chooseCalendar(email: String, id: String): Prefs =
        call(Dispatchers.IO, "choose_calendar", settings, email, id, read = ::toPrefs)

    private fun toPrefs(json: PyObject?): Prefs {
        val o = JSONObject(json.toString())
        val calendarIds = o.getJSONObject("calendar_ids")
        return Prefs(
            o.getString("timezone"), o.getInt("default_duration_minutes"), o.getInt("reminder_minutes"),
            o.getString("default_color_id"), o.getString("calendar_id"), o.strings("timezones"),
            o.getBoolean("check_conflicts"), o.getBoolean("find_similar"),
            o.strings("accounts"), o.getString("account"),
            calendarIds.keys().asSequence().associateWith { calendarIds.getString(it) }, o.getBoolean("accounts_known"),
        )
    }

    suspend fun savePrefs(changes: JSONObject) = call(Dispatchers.IO, "save_settings", settings, changes.toString()) { }

    private fun toResult(o: JSONObject) = CreateResult(
        o.getInt("key"), o.getString("status"), o.getString("link"), o.getString("error"), o.getBoolean("needs_signin"),
    )

    private fun toDraft(key: Int, o: JSONObject) = Draft(
        key = key,
        title = o.getString("title"),
        date = o.text("date")?.let(LocalDate::parse),
        endDate = o.text("end_date")?.let(LocalDate::parse),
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
        movedFrom = o.optJSONArray("moved_from")?.let { old ->
            fun part(i: Int): String? = if (old.isNull(i)) null else old.getString(i)
            part(0) to part(1)
        },
    )

    private fun toCheck(o: JSONObject) =
        Check(o.getBoolean("is_valid"), o.strings("errors"), o.strings("warnings"), o.strings("invalid_fields").toSet())
}

private fun JSONObject.text(key: String): String? = if (isNull(key)) null else getString(key)

private fun JSONObject.strings(key: String): List<String> =
    getJSONArray(key).let { a -> List(a.length()) { a.getString(it) } }

private fun JSONArray.objects(): List<JSONObject> = List(length()) { getJSONObject(it) }
