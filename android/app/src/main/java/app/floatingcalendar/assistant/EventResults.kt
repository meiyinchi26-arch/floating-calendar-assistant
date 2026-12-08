package app.floatingcalendar.assistant

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import java.time.format.DateTimeFormatter
import java.util.Locale

private sealed interface State {
    data object Reading : State
    data class Done(val events: List<ParsedEvent>) : State
    data class Failed(val message: String) : State
}

private val DATE_FORMAT = DateTimeFormatter.ofPattern("yyyy/M/d（EEE）", Locale.TRADITIONAL_CHINESE)

/** Reads [text] and shows every event found in it. */
@Composable
fun EventResults(text: String, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val state by produceState<State>(State.Reading, text) {
        value = State.Reading
        value = try {
            State.Done(Parser.parse(context, text))
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            State.Failed(e.message ?: e.javaClass.simpleName)
        }
    }
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        when (val s = state) {
            State.Reading -> Text(stringResource(R.string.reading))
            is State.Failed -> Text(stringResource(R.string.failed, s.message), color = MaterialTheme.colorScheme.error)
            is State.Done -> if (s.events.isEmpty()) {
                Text(stringResource(R.string.nothing_found))
            } else {
                Text(stringResource(R.string.found_events, s.events.size), style = MaterialTheme.typography.titleSmall)
                s.events.forEach { EventCard(it) }
            }
        }
    }
}

@Composable
private fun EventCard(event: ParsedEvent) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(event.title.ifBlank { stringResource(R.string.no_title) }, style = MaterialTheme.typography.titleLarge)
            Field(R.string.label_date, event.date?.format(DATE_FORMAT), "date" in event.ambiguous)
            val time = when {
                event.allDay -> stringResource(R.string.all_day)
                event.startTime == null -> null
                event.endTime == null -> event.startTime
                else -> "${event.startTime} – ${event.endTime}"
            }
            Field(R.string.label_time, time, "start_time" in event.ambiguous || "end_time" in event.ambiguous)
            if ("end_time" in event.defaulted) Note(stringResource(R.string.default_end))
            if (event.location != null) Field(R.string.label_location, event.location, "location" in event.ambiguous)
            if (event.guests.isNotEmpty()) {
                Field(R.string.label_guests, event.guests.joinToString("\n"), "attendees" in event.ambiguous)
            }
            event.warnings.forEach { Note(it) }
        }
    }
}

/** A null [value] means the text did not contain it; [check] marks a value the parser had to guess. */
@Composable
private fun Field(label: Int, value: String?, check: Boolean) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(stringResource(label), Modifier.width(56.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(
            value ?: stringResource(R.string.not_found),
            Modifier.weight(1f),
            color = if (value == null) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface,
        )
        if (check) {
            Text(
                stringResource(R.string.check),
                color = MaterialTheme.colorScheme.tertiary,
                style = MaterialTheme.typography.labelLarge,
            )
        }
    }
}

@Composable
private fun Note(text: String) =
    Text(text, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
