package app.floatingcalendar.assistant

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts.StartActivityForResult
import androidx.activity.result.contract.ActivityResultContracts.StartIntentSenderForResult
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TimePicker
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.material3.rememberTimePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

private val DATE_FORMAT = DateTimeFormatter.ofPattern("yyyy/M/d（EEE）", Locale.TRADITIONAL_CHINESE)
private val SHORT_DATE_FORMAT = DateTimeFormatter.ofPattern("M/d（EEE）", Locale.TRADITIONAL_CHINESE)

/** The events found in the text, editable, with the calendar to use and the button that creates them. */
@Composable
fun EventEditor(model: EventsViewModel, modifier: Modifier = Modifier) {
    val signIn = rememberLauncherForActivityResult(StartIntentSenderForResult()) { model.onScreenResult(it.data) }
    val choose = rememberLauncherForActivityResult(StartActivityForResult()) { model.onAccountChosen(it.data) }
    val screen = model.screenToOpen
    LaunchedEffect(screen) {
        if (screen != null) {
            model.onScreenOpened()
            when (screen) {
                is GoogleScreen.ChooseAccount -> choose.launch(screen.intent)
                is GoogleScreen.Agree -> signIn.launch(IntentSenderRequest.Builder(screen.screen.intentSender).build())
            }
        }
    }
    if (model.confirmSender) {
        AlertDialog(
            onDismissRequest = model::doNotSend,
            title = { Text(stringResource(R.string.send_as_title)) },
            text = { Text(stringResource(R.string.send_as, model.account.orEmpty(), model.invited.joinToString("\n"))) },
            confirmButton = {
                TextButton(onClick = { model.create(senderConfirmed = true) }) { Text(stringResource(R.string.send)) }
            },
            dismissButton = { TextButton(onClick = model::doNotSend) { Text(stringResource(R.string.cancel)) } },
        )
    }
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        when (model.phase) {
            Phase.READING -> Text(stringResource(R.string.reading))
            Phase.READY -> if (model.items.isEmpty()) Text(stringResource(R.string.nothing_found)) else Events(model)
            Phase.EMPTY, Phase.FAILED -> Unit
        }
        model.message?.let {
            val lines = listOf(stringResource(it.id), it.detail).filter(String::isNotBlank)
            Text(lines.joinToString("\n"), color = MaterialTheme.colorScheme.error)
        }
    }
}

@Composable
private fun Events(model: EventsViewModel) {
    val several = model.items.size > 1
    if (several) {
        Text(stringResource(R.string.found_events, model.items.size), style = MaterialTheme.typography.titleSmall)
    }
    model.items.forEach { EventCard(it, several, model) }

    val done = model.items.count { it.done }
    val moved = model.items.count { it.result?.status == "moved" }
    listOfNotNull(
        (done - moved).takeIf { it > 0 }?.let { stringResource(R.string.added_events, it) },
        moved.takeIf { it > 0 }?.let { stringResource(R.string.moved_events, it) },
    ).forEach {
        Text(it, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.titleMedium)
    }
    if (model.items.all { it.done }) return
    AccountChoice(model)
    CalendarChoice(model)
    val unchecked = model.conflicts.unchecked
    when {
        model.conflicts.error.isNotEmpty() -> Note(stringResource(R.string.conflicts_failed))
        unchecked.isNotEmpty() -> Note(stringResource(R.string.conflicts_unchecked, unchecked.joinToString("、")))
    }
    val count = model.remaining.size
    val moving = model.remaining.any { it.move != null }
    Button(onClick = { model.create() }, Modifier.fillMaxWidth(), enabled = model.canCreate) {
        Text(
            when {
                model.creating && model.progress.second > 1 ->
                    stringResource(R.string.creating_several, model.progress.first, model.progress.second)
                model.creating -> stringResource(R.string.creating)
                moving && count == 1 -> stringResource(R.string.move)
                moving -> stringResource(R.string.create_or_move, count)
                done > 0 -> stringResource(R.string.create_remaining, count)
                several -> stringResource(R.string.create_several, count)
                else -> stringResource(R.string.create)
            }
        )
    }
    if (model.remaining.any { it.check?.valid == false }) Note(stringResource(R.string.not_ready))
}

/** The account the events go to; the last line of the list signs in to another one. */
@Composable
private fun AccountChoice(model: EventsViewModel) {
    val account = model.account ?: return
    val remark = if (model.google == Google.SIGNED_OUT) stringResource(R.string.not_connected) else null
    Choice<String?>(
        R.string.account, account, model.prefs.accounts + null, !model.busy, remark, wrap = true,
        text = { it ?: stringResource(R.string.add_account) },
    ) { if (it == null) model.addAccount() else model.select(it) }
}

@Composable
private fun CalendarChoice(model: EventsViewModel) {
    if (model.calendars.isEmpty()) return
    val chosen = model.calendars.firstOrNull { it.id == model.prefs.calendarId } ?: model.calendars.firstOrNull { it.primary } ?: return
    Choice(R.string.calendar, chosen, model.calendars, !model.busy, text = { it.name }) {
        model.chooseCalendar(if (it.primary) "primary" else it.id)
    }
}

@Composable
private fun EventCard(item: Item, several: Boolean, model: EventsViewModel) {
    val key = item.draft.key
    var open by rememberSaveable(key) { mutableStateOf(!several) }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (several || item.done) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (several && !item.done) {
                        Checkbox(item.included, { model.include(key, it) }, enabled = !model.creating)
                    }
                    Summary(item, Modifier.weight(1f))
                    if (several && !item.done) {
                        TextButton(onClick = { open = !open }) {
                            Text(stringResource(if (open) R.string.collapse else R.string.edit))
                        }
                    }
                }
            }
            if (item.toCreate) {
                // The event to be moved is no conflict with itself.
                ConflictNote(model.conflicts.byKey[key].orEmpty().filter { it.sameText || it.eventId != item.move?.event?.eventId })
                SimilarChoice(item, model)
            }
            // The only one left, after removing the others, is always open.
            if ((open || !several) && !item.done) {
                Fields(item, !model.creating) { model.edit(key, it) }
                if (several) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        TextButton(onClick = { model.copyGuestsAndColor(key) }, enabled = !model.creating && item.move == null) {
                            Text(stringResource(R.string.copy_to_others))
                        }
                        TextButton(onClick = { model.remove(key) }, enabled = !model.creating) {
                            Text(stringResource(R.string.remove), color = MaterialTheme.colorScheme.error)
                        }
                    }
                }
            }
            val result = item.result
            if (result?.done == true && result.link.startsWith("https://")) {
                val browser = LocalUriHandler.current
                TextButton(onClick = { browser.openUri(result.link) }) { Text(stringResource(R.string.open_in_google)) }
            } else if (result != null && !result.done) {
                Text(result.error, color = MaterialTheme.colorScheme.error)
            }
        }
    }
}

/** Events with a similar name: the user says whether this is a new time for one of them. */
@Composable
private fun SimilarChoice(item: Item, model: EventsViewModel) {
    if (item.similar.isEmpty()) return
    val key = item.draft.key
    val enabled = !model.creating
    val (movable, others) = item.similar.partition { it.editable }

    @Composable
    fun describe(event: Similar): String {
        val time = if (event.allDay) stringResource(R.string.clash_all_day, event.time) else event.time
        return stringResource(R.string.clash, event.title.ifBlank { stringResource(R.string.no_title) }, event.calendar, time)
    }

    Surface(color = MaterialTheme.colorScheme.secondaryContainer, shape = MaterialTheme.shapes.small) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)) {
            if (movable.isNotEmpty()) {
                Text(stringResource(R.string.similar_title), style = MaterialTheme.typography.labelLarge)
                Option(stringResource(R.string.create_new), item.move == null, enabled) { model.move(key, null) }
                movable.forEach { event ->
                    val taken = model.takenByOther(key, event)
                    val text = listOfNotNull(
                        stringResource(R.string.move_event, describe(event)),
                        if (event.recurring) stringResource(R.string.only_this_one) else null,
                        if (taken) stringResource(R.string.already_chosen) else null,
                    ).joinToString("\n")
                    Option(text, event.sameAs(item.move?.event), enabled && !taken) { model.move(key, event) }
                }
            }
            others.forEach { Text(stringResource(R.string.not_yours, describe(it)), style = MaterialTheme.typography.bodyMedium) }
            item.move?.let { move ->
                Text(stringResource(R.string.move_note), style = MaterialTheme.typography.bodySmall)
                if (move.event.guests > 0) {
                    ToggleText(stringResource(R.string.notify_guests, move.event.guests), move.notify, enabled) {
                        model.notifyGuests(key, it)
                    }
                }
            }
        }
    }
}

@Composable
private fun Option(text: String, chosen: Boolean, enabled: Boolean, onChoose: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().selectable(chosen, enabled = enabled, role = Role.RadioButton, onClick = onChoose)
            .padding(vertical = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(chosen, onClick = null, enabled = enabled)
        Text(text)
    }
}

/** What is already at the same time: a warning only, it never stops the event from being created. */
@Composable
private fun ConflictNote(clashes: List<Clash>) {
    if (clashes.isEmpty()) return
    val lines = clashes.take(3).map { clash ->
        val title = clash.title.ifBlank { stringResource(R.string.no_title) }
        val time = if (clash.allDay) stringResource(R.string.clash_all_day, clash.time) else clash.time
        if (clash.sameText) stringResource(R.string.clash_same_text, title, time)
        else stringResource(R.string.clash, title, clash.calendar, time)
    } + listOfNotNull(clashes.size.takeIf { it > 3 }?.let { stringResource(R.string.clash_more, it - 3) })
    Surface(color = MaterialTheme.colorScheme.tertiaryContainer, shape = MaterialTheme.shapes.small) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)) {
            Text(
                stringResource(R.string.same_time_title),
                color = MaterialTheme.colorScheme.onTertiaryContainer,
                style = MaterialTheme.typography.labelLarge,
            )
            lines.forEach {
                Text(it, color = MaterialTheme.colorScheme.onTertiaryContainer, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun Summary(item: Item, modifier: Modifier) {
    val draft = item.draft
    val time = when {
        draft.allDay -> stringResource(R.string.all_day)
        draft.start == null -> stringResource(R.string.no_time)
        else -> listOfNotNull(draft.start, draft.end).joinToString(" – ")
    }
    Column(modifier) {
        Text(draft.title.ifBlank { stringResource(R.string.no_title) }, style = MaterialTheme.typography.titleLarge)
        val last = draft.endDate?.takeIf { draft.severalDays }
        val days = draft.date?.format(DATE_FORMAT)?.let { if (last != null) "$it – ${last.format(SHORT_DATE_FORMAT)}" else it }
        Text(days ?: stringResource(R.string.no_date))
        Text(time)
        if (draft.location.isNotBlank()) Text(draft.location)
        when (item.result?.status) {
            "created" -> Text(stringResource(R.string.added), color = MaterialTheme.colorScheme.primary)
            "moved" -> Text(stringResource(R.string.moved), color = MaterialTheme.colorScheme.primary)
            "exists" -> Text(stringResource(R.string.already_there), color = MaterialTheme.colorScheme.primary)
            else -> if (item.included && item.check?.valid == false) {
                Text(stringResource(R.string.needs_attention), color = MaterialTheme.colorScheme.error)
            }
        }
    }
}

@Composable
private fun Fields(item: Item, enabled: Boolean, edit: ((Draft) -> Draft) -> Unit) {
    val draft = item.draft
    val own = enabled && item.move == null // a moved event keeps its title, guests, description, reminder and color
    val invalid = item.check?.invalidFields.orEmpty()

    /** The remark under a field: a guess to check, or a default. */
    @Composable
    fun remark(key: String): String? = when (key) {
        in draft.ambiguous -> stringResource(R.string.check)
        in draft.defaulted -> stringResource(R.string.is_default)
        else -> null
    }

    InputField(R.string.label_title, draft.title, own, "title" in invalid) { v -> edit { it.copy(title = v) } }
    DateField(R.string.label_date, draft.date, enabled, "date" in invalid, remark("date")) { v -> edit { it.withDate(v) } }
    DateField(
        R.string.label_end_date, draft.endDate.takeIf { draft.severalDays }, enabled, "end_date" in invalid,
        null, empty = stringResource(R.string.same_day), from = draft.date, onClear = { edit { it.withEndDate(null) } },
    ) { v -> edit { it.withEndDate(v) } }
    Toggle(R.string.all_day, draft.allDay, enabled) { v -> edit { it.withAllDay(v) } }
    if (!draft.allDay) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            val half = Modifier.weight(1f)
            TimeField(R.string.label_start, draft.start, enabled, "start_time" in invalid, remark("start_time"), half) { v ->
                edit { it.withStart(v) }
            }
            TimeField(R.string.label_end, draft.end, enabled, "end_time" in invalid, remark("end_time"), half) { v ->
                edit { it.withEnd(v) }
            }
        }
    }
    val browser = LocalUriHandler.current
    InputField(R.string.label_location, draft.location, enabled, false, remark("location"), trailing = mapsUrl(draft.location)?.let { url ->
        { TextButton(onClick = { browser.openUri(url) }) { Text(stringResource(R.string.open_map)) } }
    }) { v ->
        edit { it.withLocation(v) }
    }
    InputField(
        R.string.label_guests, draft.guests, own, "attendees" in invalid, remark("attendees"), KeyboardType.Email,
    ) { v -> edit { it.withGuests(v) } }
    if (draft.guests.isNotBlank()) {
        Toggle(R.string.send_invitations, draft.invite, own) { v -> edit { it.copy(invite = v) } }
    }
    InputField(R.string.label_description, draft.description, own, false, singleLine = false) { v ->
        edit { it.copy(description = v) }
    }
    ReminderField(R.string.label_reminder, draft.reminder, own, remark("reminder")) { v -> edit { it.withReminder(v) } }
    ColorField(R.string.label_color, draft.colorId, own) { v -> edit { it.copy(colorId = v) } }
    item.check?.errors.orEmpty().forEach { Text(it, color = MaterialTheme.colorScheme.error) }
    (draft.warnings + item.check?.warnings.orEmpty()).distinct().forEach { Note(it) }
    if (draft.ambiguous.isNotEmpty()) {
        Toggle(R.string.acknowledge, draft.acknowledged, enabled) { v -> edit { it.copy(acknowledged = v) } }
    }
}

@Composable
private fun InputField(
    label: Int,
    value: String,
    enabled: Boolean,
    error: Boolean,
    remark: String? = null,
    keyboard: KeyboardType = KeyboardType.Text,
    singleLine: Boolean = true,
    trailing: (@Composable () -> Unit)? = null,
    onChange: (String) -> Unit,
) {
    OutlinedTextField(
        value, onChange, Modifier.fillMaxWidth(),
        enabled = enabled,
        isError = error,
        singleLine = singleLine,
        label = { Text(stringResource(label)) },
        trailingIcon = trailing,
        supportingText = remark?.let { { Remark(it) } },
        keyboardOptions = KeyboardOptions(keyboardType = keyboard),
    )
}

/**
 * A Google Maps search for the place, as core/services/maps.py makes it: no API key, and the Maps app opens it if it is
 * installed. Null when there is no place.
 */
fun mapsUrl(place: String): String? = place.split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
    .takeIf { it.isNotEmpty() }
    ?.let { "https://www.google.com/maps/search/?api=1&query=" + Uri.encode(it) }

/** Looks like a text field, but opens a picker. */
@Composable
fun PickerField(
    label: Int,
    value: String,
    enabled: Boolean,
    error: Boolean,
    remark: String?,
    modifier: Modifier,
    leading: (@Composable () -> Unit)? = null,
    onClick: () -> Unit,
) {
    Box(modifier) {
        OutlinedTextField(
            value, {}, Modifier.fillMaxWidth(),
            enabled = enabled,
            readOnly = true,
            isError = error,
            singleLine = true,
            label = { Text(stringResource(label)) },
            leadingIcon = leading,
            supportingText = remark?.let { { Remark(it) } },
        )
        val action = stringResource(label)
        Box(Modifier.matchParentSize().clickable(enabled, onClickLabel = action, role = Role.Button, onClick = onClick))
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DateField(
    label: Int,
    date: LocalDate?,
    enabled: Boolean,
    error: Boolean,
    remark: String?,
    empty: String = stringResource(R.string.no_date),
    from: LocalDate? = null,
    onClear: (() -> Unit)? = null,
    onPick: (LocalDate) -> Unit,
) {
    var open by rememberSaveable { mutableStateOf(false) }
    PickerField(label, date?.format(DATE_FORMAT) ?: empty, enabled, error, remark, Modifier.fillMaxWidth()) { open = true }
    if (!open) return
    // The picker counts in UTC days.
    val state = rememberDatePickerState((date ?: from ?: LocalDate.now()).atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli())
    DatePickerDialog(
        onDismissRequest = { open = false },
        confirmButton = {
            TextButton(onClick = {
                open = false
                state.selectedDateMillis?.let { onPick(Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate()) }
            }) { Text(stringResource(R.string.ok)) }
        },
        dismissButton = {
            Row {
                if (onClear != null) {
                    TextButton(onClick = { open = false; onClear() }) { Text(stringResource(R.string.same_day)) }
                }
                TextButton(onClick = { open = false }) { Text(stringResource(R.string.cancel)) }
            }
        },
    ) { DatePicker(state) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TimeField(
    label: Int,
    time: LocalTime?,
    enabled: Boolean,
    error: Boolean,
    remark: String?,
    modifier: Modifier,
    onPick: (LocalTime) -> Unit,
) {
    var open by rememberSaveable { mutableStateOf(false) }
    PickerField(label, time?.toString() ?: stringResource(R.string.no_time), enabled, error, remark, modifier) { open = true }
    if (!open) return
    val state = rememberTimePickerState(time?.hour ?: 9, time?.minute ?: 0, is24Hour = true)
    AlertDialog(
        onDismissRequest = { open = false },
        title = { Text(stringResource(label)) },
        text = { TimePicker(state) },
        confirmButton = {
            TextButton(onClick = {
                open = false
                onPick(LocalTime.of(state.hour, state.minute))
            }) { Text(stringResource(R.string.ok)) }
        },
        dismissButton = { TextButton(onClick = { open = false }) { Text(stringResource(R.string.cancel)) } },
    )
}

@Composable
private fun Toggle(label: Int, value: Boolean, enabled: Boolean, onChange: (Boolean) -> Unit) =
    ToggleText(stringResource(label), value, enabled, onChange)

@Composable
private fun ToggleText(text: String, value: Boolean, enabled: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth()
            .toggleable(value, enabled = enabled, role = Role.Checkbox, onValueChange = onChange)
            .padding(vertical = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Checkbox(value, onCheckedChange = null, enabled = enabled)
        Text(text)
    }
}

@Composable
private fun Remark(text: String) = Text(text, color = MaterialTheme.colorScheme.tertiary)

@Composable
fun Note(text: String) =
    Text(text, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
