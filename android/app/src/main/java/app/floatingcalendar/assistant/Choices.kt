package app.floatingcalendar.assistant

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExposedDropdownMenuAnchorType
import androidx.compose.material3.ExposedDropdownMenuBox
import androidx.compose.material3.ExposedDropdownMenuDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringArrayResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp

private val DURATIONS = listOf(15, 30, 45, 60, 90, 120, 180)
private val REMINDERS = listOf(0, 5, 10, 15, 30, 60, 120, 1440)

/** Google's event colors; the position is the colorId (as in core/models/event_colors.py), 0 is the calendar's own. */
val EVENT_COLORS = listOf(
    0, 0xa4bdfc, 0x7ae7bf, 0xdbadff, 0xff887c, 0xfbd75b, 0xffb878, 0x46d6db, 0xe1e1e1, 0x5484ed, 0x51b749, 0xdc2127,
)

/** The defaults for events whose text does not say otherwise. Saved as soon as something is chosen. */
@Composable
fun SettingsSection(model: EventsViewModel) {
    val prefs = model.prefs
    val enabled = !model.creating
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Choice(R.string.setting_duration, prefs.duration, (DURATIONS + prefs.duration).distinct().sorted(), enabled,
            text = { lengthText(it) }) { model.change(prefs.copy(duration = it)) }
        ReminderField(R.string.setting_reminder, prefs.reminder, enabled) { model.change(prefs.copy(reminder = it)) }
        ColorField(R.string.setting_color, prefs.colorId, enabled) { model.change(prefs.copy(colorId = it)) }
        Choice(R.string.setting_timezone, prefs.timezone, prefs.timezones, enabled, text = { it }) {
            model.change(prefs.copy(timezone = it))
        }
        Row(Modifier.fillMaxWidth().toggleable(prefs.checkConflicts, enabled, Role.Switch) {
            model.change(prefs.copy(checkConflicts = it))
        }, verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.setting_conflicts), Modifier.weight(1f))
            Switch(prefs.checkConflicts, null, enabled = enabled)
        }
        Row(Modifier.fillMaxWidth().toggleable(prefs.findSimilar, enabled, Role.Switch) {
            model.change(prefs.copy(findSimilar = it))
        }, verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.setting_similar), Modifier.weight(1f))
            Switch(prefs.findSimilar, null, enabled = enabled)
        }
        Note(stringResource(R.string.settings_note))
        Note(stringResource(R.string.version, BuildConfig.VERSION_NAME))
    }
}

@Composable
fun ReminderField(label: Int, minutes: Int, enabled: Boolean, remark: String? = null, onPick: (Int) -> Unit) =
    Choice(label, minutes, (REMINDERS + minutes).distinct().sorted(), enabled, remark, text = {
        if (it == 0) stringResource(R.string.at_start) else stringResource(R.string.before, lengthText(it))
    }, onPick = onPick)

@Composable
fun ColorField(label: Int, colorId: String, enabled: Boolean, onPick: (String) -> Unit) {
    val names = stringArrayResource(R.array.event_colors)
    Choice(label, colorId.toIntOrNull() ?: 0, EVENT_COLORS.indices.toList(), enabled, text = { names[it] }, leading = {
        val dot = Modifier.size(20.dp)
        Box(
            if (it == 0) dot.border(1.dp, MaterialTheme.colorScheme.outline, CircleShape)
            else dot.background(Color(0xff000000L or EVENT_COLORS[it].toLong()), CircleShape)
        )
    }) { onPick(if (it == 0) "" else it.toString()) }
}

@Composable
private fun lengthText(minutes: Int): String = when {
    minutes > 0 && minutes % 1440 == 0 -> stringResource(R.string.days, minutes / 1440)
    minutes > 0 && minutes % 60 == 0 -> stringResource(R.string.hours, minutes / 60)
    else -> stringResource(R.string.minutes, minutes)
}

/** A field that opens a list: Android's standard drop-down, with its arrow. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun <T> Choice(
    label: Int,
    value: T,
    options: List<T>,
    enabled: Boolean,
    remark: String? = null,
    wrap: Boolean = false, // show all of a long text
    text: @Composable (T) -> String,
    leading: (@Composable (T) -> Unit)? = null,
    onPick: (T) -> Unit,
) {
    var open by remember { mutableStateOf(false) }
    ExposedDropdownMenuBox(open, onExpandedChange = { if (enabled) open = it }) {
        OutlinedTextField(
            text(value), {},
            Modifier.fillMaxWidth().menuAnchor(ExposedDropdownMenuAnchorType.PrimaryNotEditable, enabled),
            enabled = enabled,
            readOnly = true,
            singleLine = !wrap,
            label = { Text(stringResource(label)) },
            leadingIcon = leading?.let { { it(value) } },
            trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(open) },
            supportingText = remark?.let { { Text(it, color = MaterialTheme.colorScheme.tertiary) } },
        )
        ExposedDropdownMenu(open, onDismissRequest = { open = false }) {
            options.forEach { option ->
                DropdownMenuItem(
                    text = { Text(text(option)) },
                    leadingIcon = leading?.let { { it(option) } },
                    onClick = {
                        open = false
                        if (option != value) onPick(option)
                    },
                )
            }
        }
    }
}
