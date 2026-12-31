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

    override fun onResume() {
        super.onResume()
        model.refreshAccounts() // the sheet over another app may have changed them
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
        Accounts(model)
        var settings by rememberSaveable { mutableStateOf(false) }
        TextButton(onClick = { settings = !settings }) {
            Text(stringResource(if (settings) R.string.hide_settings else R.string.settings))
        }
        if (settings) SettingsSection(model)
    }
}

/** Every account that is signed in, each with its own way out. */
@Composable
private fun Accounts(model: EventsViewModel) {
    val disconnected = model.google == Google.SIGNED_OUT
    Column {
        model.prefs.accounts.forEach { email ->
            val text = if (disconnected && email == model.account) R.string.account_not_connected else R.string.signed_in_as
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(stringResource(text, email), Modifier.weight(1f))
                TextButton(onClick = { model.signOut(email) }, enabled = !model.busy) { Text(stringResource(R.string.sign_out)) }
            }
        }
        if (disconnected || (model.account == null && model.google != Google.UNKNOWN)) {
            OutlinedButton(onClick = model::signIn, enabled = !model.busy) { Text(stringResource(R.string.sign_in)) }
        }
        if (model.account != null) {
            TextButton(onClick = model::addAccount, enabled = !model.busy) { Text(stringResource(R.string.add_account)) }
        }
    }
}
