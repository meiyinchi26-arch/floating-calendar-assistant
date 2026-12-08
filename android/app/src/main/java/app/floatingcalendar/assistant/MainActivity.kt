package app.floatingcalendar.assistant

import android.content.ClipboardManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp

/** The screen behind the app icon: explains the selection menu and lets the user paste text. */
class MainActivity : ComponentActivity() {
    private val model by viewModels<EventsViewModel>()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            AppTheme { Surface(Modifier.fillMaxSize()) { PasteScreen(model, ::clipboardText) } }
        }
    }

    private fun clipboardText(): String {
        val clip = getSystemService(ClipboardManager::class.java).primaryClip ?: return ""
        return if (clip.itemCount > 0) clip.getItemAt(0).coerceToText(this).toString() else ""
    }
}

@Composable
private fun PasteScreen(model: EventsViewModel, clipboardText: () -> String) {
    var input by rememberSaveable { mutableStateOf("") }
    val focus = LocalFocusManager.current

    Column(
        Modifier.verticalScroll(rememberScrollState()).safeDrawingPadding().padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text(stringResource(R.string.app_name), style = MaterialTheme.typography.headlineMedium)
        Text(stringResource(R.string.intro))
        OutlinedTextField(
            value = input,
            onValueChange = { input = it },
            modifier = Modifier.fillMaxWidth(),
            label = { Text(stringResource(R.string.input_label)) },
            placeholder = { Text(stringResource(R.string.input_example)) },
            minLines = 4,
        )
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            OutlinedButton(onClick = { clipboardText().let { if (it.isNotBlank()) input = it } }) {
                Text(stringResource(R.string.paste))
            }
            Button(
                onClick = { focus.clearFocus(); model.open(input, again = true) },
                enabled = input.isNotBlank() && !model.creating,
            ) {
                Text(stringResource(R.string.read_text))
            }
        }
        EventEditor(model)
        Account(model)
        var settings by rememberSaveable { mutableStateOf(false) }
        TextButton(onClick = { settings = !settings }) {
            Text(stringResource(if (settings) R.string.hide_settings else R.string.settings))
        }
        if (settings) SettingsSection(model)
    }
}

@Composable
private fun Account(model: EventsViewModel) {
    val email = model.account
    if (email != null) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.signed_in_as, email), Modifier.weight(1f))
            TextButton(onClick = model::signOut, enabled = !model.creating) { Text(stringResource(R.string.sign_out)) }
        }
    } else if (model.google != Google.UNKNOWN) {
        OutlinedButton(onClick = model::signIn, enabled = !model.creating) { Text(stringResource(R.string.sign_in)) }
    }
}
