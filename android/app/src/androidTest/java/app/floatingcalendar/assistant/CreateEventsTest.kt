package app.floatingcalendar.assistant

import android.app.PendingIntent
import android.content.Intent
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextReplacement
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/** From the selected text to the event in the calendar, with tests/shared/fake_google.py instead of Google. */
@RunWith(AndroidJUnit4::class)
class CreateEventsTest {
    @get:Rule
    val screen = createEmptyComposeRule()

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val app = instrumentation.targetContext
    private val realAccess = GoogleAccess.create
    private lateinit var server: PyObject
    private lateinit var rest: PyObject
    private lateinit var realUrl: PyObject
    private val access = FakeAccess()

    inner class FakeAccess : GoogleAccess {
        var token = "good-token"
        var signedIn = true
        var revoked = ""

        override suspend fun request(): Access = if (signedIn) Access.Granted(token) else {
            val consent = Intent().setClassName(instrumentation.context, "app.floatingcalendar.assistant.test.ConsentActivity")
            Access.AskUser(PendingIntent.getActivity(app, 0, consent, PendingIntent.FLAG_IMMUTABLE))
        }

        override fun read(result: Intent?): Access.Granted {
            if (result?.getBooleanExtra("agreed", false) != true) throw NotAllPermissions()
            signedIn = true
            return Access.Granted(token)
        }

        override suspend fun discard(token: String) {
            this.token = "good-token"
        }

        override suspend fun revoke(email: String) {
            revoked = email
            signedIn = false
        }
    }

    @Before
    fun start() {
        File(app.filesDir, "settings.json").delete()
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        val python = Python.getInstance()
        val scope = python.builtins.callAttr("dict")
        val source = instrumentation.context.assets.open("fake_google.py").bufferedReader().readText()
        python.builtins.callAttr("exec", source, scope)
        server = scope.callAttr("get", "FakeGoogle").call()
        rest = python.getModule("core.services.google_rest")
        realUrl = rest["BASE_URL"]!!
        rest["BASE_URL"] = server["url"]
        GoogleAccess.create = { access }
    }

    @After
    fun stop() {
        GoogleAccess.create = realAccess
        rest["BASE_URL"] = realUrl
        server.callAttr("stop")
    }

    private fun capture(text: String): ActivityScenario<CaptureActivity> = ActivityScenario.launch(
        Intent(app, CaptureActivity::class.java).setAction(Intent.ACTION_PROCESS_TEXT)
            .putExtra(Intent.EXTRA_PROCESS_TEXT, text)
    )

    private fun waitFor(text: String, substring: Boolean = false) =
        screen.waitUntil(15_000) { screen.onAllNodesWithText(text, substring).fetchSemanticsNodes().isNotEmpty() }

    private fun click(text: String) = screen.onNodeWithText(text).performScrollTo().performClick()

    private fun titles() = server.callAttr("titles").asList().map { it.toString() }

    @Test
    fun createsTheEventAsEdited() {
        capture("2099-11-20 下午三點開會").use {
            waitFor("行事曆：", substring = true)
            screen.onNode(hasSetTextAction() and hasText("開會")).performTextReplacement("週會")
            screen.waitForIdle()
            screen.waitUntil(5_000) { runCatching { screen.onNodeWithText("建立").assertIsEnabled() }.isSuccess }
            click("建立")
            waitFor("已加入 1 個活動")
            assertEquals(listOf("週會"), titles())
        }
    }

    @Test
    fun signsInFirstAndThenGoesOn() {
        access.signedIn = false
        capture("2099-11-20 下午三點開會").use {
            waitFor("建立")
            click("建立")
            waitFor("已加入 1 個活動")
            assertEquals(listOf("開會"), titles())
        }
    }

    @Test
    fun renewsAnExpiredToken() {
        capture("2099-11-20\n0900 部門會議\n1030 客戶簡報").use {
            waitFor("行事曆：", substring = true)
            access.token = "expired"
            click("建立 2 個活動")
            waitFor("已加入 2 個活動")
            assertEquals(listOf("部門會議", "客戶簡報"), titles())
        }
    }

    @Test
    fun aGuessHasToBeConfirmed() {
        capture("2099-11-20 下午三點開會 amy@example.com").use {
            waitFor("建立")
            screen.onNodeWithText("建立").assertIsNotEnabled()
            click("我已確認標示「請確認」的欄位")
            screen.waitUntil(5_000) { runCatching { screen.onNodeWithText("建立").assertIsEnabled() }.isSuccess }
            assertTrue(titles().isEmpty())
        }
    }

    @Test
    fun afterAFailureOnlyTheRestIsSent() {
        server["fail_titles"]!!.callAttr("add", "客戶簡報")
        capture("2099-11-20\n0900 部門會議\n1030 客戶簡報\n1300 專案討論").use { activity ->
            waitFor("行事曆：", substring = true)
            click("建立 3 個活動")
            waitFor("建立剩下的 1 個")
            assertEquals(listOf("部門會議", "專案討論"), titles())
            activity.recreate()                                       // rotating the phone loses nothing
            waitFor("建立剩下的 1 個")
            server["fail_titles"]!!.callAttr("clear")
            click("建立剩下的 1 個")
            waitFor("已加入 3 個活動")
            assertEquals(listOf("部門會議", "專案討論", "客戶簡報"), titles())
        }
    }

    @Test
    fun usesAndRemembersTheChosenCalendar() {
        capture("2099-11-20 下午三點開會").use {
            waitFor("行事曆：me@example.com")
            click("行事曆：me@example.com")
            screen.onNodeWithText("Work").performClick()
            waitFor("行事曆：Work")
            click("建立")
            waitFor("已加入 1 個活動")
            assertTrue(server["requests"].toString().contains("/calendars/work@group.calendar.google.com/events"))
        }
        capture("2099-11-21 下午三點開會").use { waitFor("行事曆：Work") }
    }

    @Test
    fun signsOut() {
        ActivityScenario.launch(MainActivity::class.java).use {
            waitFor("已登入：me@example.com")
            click("登出")
            waitFor("登入 Google")
            assertEquals("me@example.com", access.revoked)
        }
    }
}
