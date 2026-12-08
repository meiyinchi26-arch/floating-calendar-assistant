package app.floatingcalendar.assistant

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.SheetValue
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp

/** The sheet shown over another app for text that was selected ("加入行事曆") or shared there. */
class CaptureActivity : ComponentActivity() {
    private val model by viewModels<EventsViewModel>()

    @OptIn(ExperimentalMaterial3Api::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        model.open(textOf(intent))
        setContent {
            AppTheme {
                ModalBottomSheet(
                    onDismissRequest = ::finish,
                    sheetState = rememberModalBottomSheetState(
                        skipPartiallyExpanded = true,
                        // While creating, stay to show how it ends.
                        confirmValueChange = { it != SheetValue.Hidden || !model.creating },
                    ),
                ) {
                    Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
                        Text(stringResource(R.string.add_to_calendar), style = MaterialTheme.typography.headlineSmall)
                        EventEditor(model, Modifier.padding(vertical = 12.dp))
                        TextButton(onClick = ::finish, Modifier.align(Alignment.End), enabled = !model.creating) {
                            Text(stringResource(R.string.close))
                        }
                    }
                }
            }
        }
    }

    private fun textOf(intent: Intent): String {
        val key = if (intent.action == Intent.ACTION_PROCESS_TEXT) Intent.EXTRA_PROCESS_TEXT else Intent.EXTRA_TEXT
        return intent.getCharSequenceExtra(key)?.toString().orEmpty()
    }
}
