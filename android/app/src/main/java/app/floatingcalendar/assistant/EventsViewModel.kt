package app.floatingcalendar.assistant

import android.app.Application
import android.app.PendingIntent
import android.content.Intent
import android.util.Log
import androidx.annotation.StringRes
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.viewModelScope
import com.google.android.gms.common.api.ApiException
import com.google.android.gms.common.api.CommonStatusCodes
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.UUID

/** A draft on the screen. [check] is null while an edit is being validated. */
data class Item(
    val draft: Draft,
    val check: Check?,
    val included: Boolean = true,
    val result: CreateResult? = null,
    val similar: List<Similar> = emptyList(), // events it may be a new time for
    val move: Move? = null, // the one the user chose to move instead of creating another
) {
    val done get() = result?.done == true
    val toCreate get() = included && !done
}

/** A text of our own, with the detail that came from Google or the shared code. */
data class Message(@param:StringRes val id: Int, val detail: String = "")

enum class Phase { EMPTY, READING, READY, FAILED }

enum class Google { UNKNOWN, SIGNED_OUT, SIGNED_IN }

/** Reads the text, keeps the edits, signs in and creates the events. Survives rotating the phone. */
class EventsViewModel(app: Application, private val saved: SavedStateHandle) : AndroidViewModel(app) {
    private val core = Core(app)
    private val access = GoogleAccess.create(app)

    var phase by mutableStateOf(Phase.EMPTY)
        private set
    var items by mutableStateOf(emptyList<Item>())
        private set
    var message by mutableStateOf<Message?>(null)
        private set
    var creating by mutableStateOf(false)
        private set
    var google by mutableStateOf(Google.UNKNOWN)
        private set
    var calendars by mutableStateOf(emptyList<GoogleCalendar>())
        private set
    var prefs by mutableStateOf(Prefs.DEFAULT)
        private set

    /** What is already at the same time as the drafts (empty while not checked, or when switched off). */
    var conflicts by mutableStateOf(Conflicts())
        private set

    /** While [creating]: how many of how many have an answer. */
    var progress by mutableStateOf(0 to 0)
        private set

    /** Google's sign-in screen, to be opened by the activity (which then calls [onScreenOpened]). */
    var screenToOpen by mutableStateOf<PendingIntent?>(null)
        private set

    /** The id of the primary calendar is the address of the account. */
    val account: String? get() = calendars.firstOrNull { it.primary }?.id
    val remaining: List<Item> get() = items.filter { it.toCreate }
    val canCreate: Boolean get() = !creating && remaining.isNotEmpty() && remaining.all { it.check?.valid == true }

    private var text: String? = null
    private var reading: Job? = null
    private var createAfterSignIn = false
    private var conflictCheck: Job? = null
    private var conflictsCheckedFor: Any? = null
    private var similarSearch: Job? = null
    private var similarSearchedFor: Any? = null

    private val loading = viewModelScope.launch { guarded { prefs = core.loadPrefs() } }

    init {
        viewModelScope.launch {
            loading.join()
            connect(ask = false)
        }
    }

    /** Change settings; they apply to the next text that is read. */
    fun change(next: Prefs) {
        val changes = next.changesFrom(prefs)
        val recheck = next.timezone != prefs.timezone || next.duration != prefs.duration ||
            next.checkConflicts != prefs.checkConflicts || next.findSimilar != prefs.findSimilar
        prefs = next
        if (recheck) {
            conflictsCheckedFor = null
            similarSearchedFor = null
            lookInCalendars()
        }
        viewModelScope.launch { guarded { core.savePrefs(changes) } }
    }

    // -- text and edits ------------------------------------------------------------------------------

    /** Read [newText]; does nothing if it is already on the screen (the activity was recreated), unless [again]. */
    fun open(newText: String, again: Boolean = false) {
        if (creating || (newText == text && !again)) return
        // One nonce per captured text: trying again, even after Android closed the app, cannot create duplicates.
        if (again || saved.get<String>(NONCE) == null) saved[NONCE] = UUID.randomUUID().toString()
        text = newText
        message = null
        items = emptyList()
        conflicts = Conflicts()
        conflictsCheckedFor = null
        similarSearchedFor = null
        phase = Phase.READING
        reading?.cancel()
        reading = viewModelScope.launch {
            try {
                loading.join()
                items = core.parse(newText, prefs).map { (draft, check) -> Item(draft, check) }
                phase = Phase.READY
                lookInCalendars()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e(TAG, "Reading failed", e)
                message = Message(R.string.failed, e.message.orEmpty())
                phase = Phase.FAILED
            }
        }
    }

    fun edit(key: Int, change: (Draft) -> Draft) {
        val item = items.firstOrNull { it.draft.key == key } ?: return
        val draft = change(item.draft)
        if (creating || item.done || draft == item.draft) return
        replace(key) { it.copy(draft = draft, check = null, result = null) }
        lookInCalendars()
        viewModelScope.launch {
            guarded {
                val check = core.check(draft, prefs)
                replace(key) { if (it.draft == draft) it.copy(check = check) else it } // else: edited again since
            }
        }
    }

    fun include(key: Int, value: Boolean) {
        if (!creating) replace(key) { it.copy(included = value) }
        lookInCalendars()
    }

    fun remove(key: Int) {
        if (!creating) items = items.filter { it.draft.key != key || it.done }
        lookInCalendars()
    }

    /** Give [event] the time of this draft instead of creating another one; null: create it after all. */
    fun move(key: Int, event: Similar?) {
        val item = items.firstOrNull { it.draft.key == key } ?: return
        if (creating || item.done || (event != null && (!event.editable || takenByOther(key, event)))) return
        replace(key) { it.copy(move = event?.let { chosen -> Move(chosen) }, result = null) }
        // A moved event keeps its length unless the text gives an end time.
        edit(key) { it.withDefaultDuration(event?.minutes ?: prefs.duration) }
    }

    fun notifyGuests(key: Int, value: Boolean) {
        if (!creating) replace(key) { it.copy(move = it.move?.copy(notify = value)) }
    }

    /** Another draft on the screen already moves this event. */
    fun takenByOther(key: Int, event: Similar) =
        items.any { it.draft.key != key && !it.done && event.sameAs(it.move?.event) }

    /** Give the guests and the color of this event to all others that are not created yet. */
    fun copyGuestsAndColor(key: Int) {
        val source = items.firstOrNull { it.draft.key == key }?.draft ?: return
        items.filter { it.draft.key != key && it.move == null }.forEach { other -> edit(other.draft.key) { it.withGuestsAndColorOf(source) } }
    }

    private fun replace(key: Int, change: (Item) -> Item) {
        items = items.map { if (it.draft.key == key) change(it) else it }
    }

    // -- Google --------------------------------------------------------------------------------------

    fun signIn() {
        message = null
        viewModelScope.launch { connect(ask = true) }
    }

    fun signOut() {
        val email = account ?: return
        viewModelScope.launch {
            if (guarded { access.revoke(email) }) {
                calendars = emptyList()
                google = Google.SIGNED_OUT
                chooseCalendar("primary")
            }
        }
    }

    fun chooseCalendar(id: String) = change(prefs.copy(calendarId = id))

    /** Get the list of calendars. Google's screen and errors are shown only if the user asked for it ([ask]). */
    private suspend fun connect(ask: Boolean) {
        try {
            when (val result = access.request()) {
                is Access.Granted -> loadCalendars(result.token, report = ask)
                is Access.AskUser -> {
                    google = Google.SIGNED_OUT
                    if (ask) screenToOpen = result.screen
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            google = Google.SIGNED_OUT
            if (ask) signInFailed(e)
        }
    }

    fun onScreenOpened() {
        screenToOpen = null
    }

    fun onScreenResult(result: Intent?) {
        viewModelScope.launch {
            try {
                val token = access.read(result).token
                val create = createAfterSignIn
                createAfterSignIn = false
                message = null
                loadCalendars(token, report = true)
                if (create) create()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                signInFailed(e)
            }
        }
    }

    private fun signInFailed(e: Exception) {
        createAfterSignIn = false
        val code = (e as? ApiException)?.statusCode
        Log.w(TAG, "Google sign-in failed: ${e.javaClass.simpleName} $code")
        // Play services reports an unknown app in several ways, sometimes only in the text.
        val unknownApp = code == CommonStatusCodes.DEVELOPER_ERROR ||
            listOf("UNREGISTERED_ON_API_CONSOLE", "28444").any { it in e.message.orEmpty() }
        message = when {
            unknownApp -> Message(R.string.sign_in_not_set_up)
            e is NotAllPermissions -> Message(R.string.sign_in_incomplete)
            code == CommonStatusCodes.CANCELED -> Message(R.string.sign_in_cancelled)
            code == CommonStatusCodes.NETWORK_ERROR -> Message(R.string.sign_in_offline)
            else -> Message(R.string.sign_in_failed, e.message.orEmpty())
        }
    }

    private suspend fun loadCalendars(firstToken: String, report: Boolean) {
        google = Google.SIGNED_IN
        guarded {
            var token = firstToken
            var list = core.listCalendars(token)
            if (list.needsSignIn) { // the token had expired; Play services gives us a new one
                access.discard(token)
                token = (access.request() as? Access.Granted)?.token ?: run {
                    google = Google.SIGNED_OUT
                    return@guarded
                }
                list = core.listCalendars(token)
            }
            if (list.error.isEmpty()) {
                calendars = list.calendars
                lookInCalendars()
                if (prefs.calendarId != "primary" && calendars.none { it.id == prefs.calendarId }) chooseCalendar("primary")
            } else if (report) {
                message = Message(R.string.google_says, list.error)
            }
        }
    }

    /** What the calendars say about the drafts: events at the same time, and events that may have been moved. */
    private fun lookInCalendars() {
        checkConflicts()
        findSimilar()
    }

    // -- events with a similar name: maybe this is a new time for one of them --------------------------

    private fun findSimilar() {
        similarSearch?.cancel()
        if (!prefs.findSimilar) {
            showSimilar(emptyMap(), keepChoice = false)
            return
        }
        similarSearch = viewModelScope.launch {
            delay(CONFLICT_DELAY_MS)
            val drafts = remaining.map { it.draft }
            val wanted = drafts.map { listOf(it.key, it.title, it.date, it.endDate, it.start, it.end, it.allDay) }
            if (creating || google != Google.SIGNED_IN || phase != Phase.READY || wanted == similarSearchedFor) {
                return@launch
            }
            try {
                val token = (access.request() as? Access.Granted)?.token ?: return@launch // never opens a screen
                val found = core.similar(token, drafts, prefs)
                if (found.needsSignIn) access.discard(token) // a new token next time
                if (found.needsSignIn || found.error.isNotEmpty()) return@launch
                similarSearchedFor = wanted
                if (!creating) showSimilar(found.byKey, keepChoice = true)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) { // the search is a help: it never stops the user
                Log.w(TAG, "Search for similar events failed: ${e.javaClass.simpleName}")
            }
        }
    }

    /** A choice already made is kept, with the event as it is now. */
    private fun showSimilar(found: Map<Int, List<Similar>>, keepChoice: Boolean) {
        val dropped = mutableListOf<Int>()
        items = items.map { item ->
            if (item.done) return@map item
            val events = found[item.draft.key].orEmpty()
            val chosen = item.move ?: return@map item.copy(similar = events)
            val now = events.firstOrNull { it.sameAs(chosen.event) }
            when {
                !keepChoice || now?.editable == false -> {
                    dropped += item.draft.key
                    item.copy(similar = events, move = null)
                }
                now == null -> item.copy(similar = listOf(chosen.event) + events)
                else -> item.copy(similar = events, move = chosen.copy(event = now))
            }
        }
        dropped.forEach { key -> edit(key) { it.withDefaultDuration(prefs.duration) } }
    }

    // -- events already at the same time --------------------------------------------------------------

    /** Look for events at the same time in all the calendars, once the edits stop; only when signed in. */
    private fun checkConflicts() {
        conflictCheck?.cancel()
        if (!prefs.checkConflicts) {
            conflicts = Conflicts()
            return
        }
        conflictCheck = viewModelScope.launch {
            delay(CONFLICT_DELAY_MS)
            val drafts = remaining.map { it.draft }
            val wanted = drafts.map { listOf(it.key, it.date, it.endDate, it.start, it.end, it.allDay) }
            if (creating || google != Google.SIGNED_IN || phase != Phase.READY || wanted == conflictsCheckedFor) {
                return@launch
            }
            try {
                val token = (access.request() as? Access.Granted)?.token ?: return@launch // never opens a screen
                val found = core.conflicts(token, drafts, prefs)
                if (found.needsSignIn) access.discard(token) // a new token next time
                conflictsCheckedFor = wanted.takeIf { found.error.isEmpty() && !found.needsSignIn }
                conflicts = found
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) { // the check is a help: it never stops the user
                Log.w(TAG, "Conflict check failed: ${e.javaClass.simpleName}")
                conflicts = Conflicts(error = e.message.orEmpty())
            }
        }
    }

    // -- creating ------------------------------------------------------------------------------------

    /** Create what is ticked and not created yet. Signs in first if necessary and then goes on by itself. */
    fun create() {
        if (!canCreate) return
        creating = true
        message = null
        viewModelScope.launch {
            try {
                for (round in 1..2) { // the second round is for a token that had expired
                    val token = when (val result = access.request()) {
                        is Access.Granted -> result.token
                        is Access.AskUser -> {
                            google = Google.SIGNED_OUT
                            createAfterSignIn = true
                            screenToOpen = result.screen
                            return@launch
                        }
                    }
                    google = Google.SIGNED_IN
                    val drafts = remaining.map { it.draft }
                    val moves = remaining.mapNotNull { item -> item.move?.let { item.draft.key to it } }.toMap()
                    progress = 0 to drafts.size
                    val results = core.createEvents(token, drafts, prefs, saved.get<String>(NONCE)!!, moves) { r ->
                        viewModelScope.launch { // back to the main thread
                            replace(r.key) { it.copy(result = r) }
                            progress = progress.first + 1 to progress.second
                        }
                    }
                    results.forEach { r -> replace(r.key) { it.copy(result = r) } }
                    if (results.none { it.needsSignIn }) break
                    access.discard(token)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (e is ApiException || e is NotAllPermissions) {
                    signInFailed(e)
                } else {
                    Log.e(TAG, "Creating failed", e)
                    message = Message(R.string.create_failed, e.message.orEmpty())
                }
            } finally {
                creating = false
                similarSearchedFor = null // an event to move may have changed: read it again
                if (remaining.isNotEmpty()) findSimilar()
            }
        }
    }

    /** Run [block]; an unexpected error is logged and shown instead of closing the app. */
    private suspend fun guarded(block: suspend () -> Unit): Boolean = try {
        block()
        true
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        Log.e(TAG, "Unexpected error", e)
        message = Message(R.string.unexpected, e.message.orEmpty())
        false
    }

    private companion object {
        const val TAG = "FloatingCalendar"
        const val NONCE = "nonce"
        const val CONFLICT_DELAY_MS = 700L
    }
}
