package app.floatingcalendar.assistant

import android.app.PendingIntent
import android.content.Intent
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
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
        var toChoose = "me@example.com"
        private val googleScreen
            get() = Intent().setClassName(instrumentation.context, "app.floatingcalendar.assistant.test.ConsentActivity")

        override fun chooser() = googleScreen

        override fun chosen(result: Intent?) = toChoose.takeIf { result?.getBooleanExtra("agreed", false) == true }

        override suspend fun request(email: String?): Access = when {
            email == "amy@example.com" -> Access.Granted("amy-token")
            signedIn -> Access.Granted(token)
            else -> Access.AskUser(PendingIntent.getActivity(app, 0, googleScreen, PendingIntent.FLAG_IMMUTABLE))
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
        server["others"]!!.callAttr("__setitem__", "amy-token", "amy@example.com")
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

    private fun pick(field: String, option: String) {
        click(field)
        screen.onNode(hasText(option) and !hasSetTextAction() and hasClickAction()).performScrollTo().performClick()
        screen.waitForIdle()
    }

    private fun titles() = server.callAttr("titles").asList().map { it.toString() }

    @Test
    fun createsTheEventAsEdited() {
        capture("2099-11-20 下午三點開會").use {
            waitFor("me@example.com")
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
            waitFor("me@example.com")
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
            waitFor("me@example.com")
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
            waitFor("me@example.com")
            pick("要加入的行事曆", "Work")
            waitFor("Work")
            click("建立")
            waitFor("已加入 1 個活動")
            assertTrue(server["requests"].toString().contains("/calendars/work@group.calendar.google.com/events"))
        }
        capture("2099-11-21 下午三點開會").use { waitFor("Work") }
    }

    private fun created(title: String): String = server["events"]!!.callAttr("values").let { values ->
        Python.getInstance().builtins.callAttr("list", values).asList().map { it.toString() }.single { "'summary': '$title'" in it }
    }

    @Test
    fun removesOneAndCopiesGuestsAndColorToTheOthers() {
        capture("2099-11-20\n0900 部門會議\n1030 客戶簡報\n1300 專案討論").use {
            waitFor("me@example.com")
            screen.onAllNodesWithText("編輯")[1].performScrollTo().performClick()
            click("移除")
            waitFor("建立 2 個活動")
            screen.onAllNodesWithText("編輯")[0].performScrollTo().performClick()
            screen.onNode(hasSetTextAction() and hasText("來賓（電子郵件）")).performScrollTo()
                .performTextReplacement("amy@example.com")
            pick("顏色", "番茄紅")
            pick("提醒", "30 分鐘前")
            click("來賓與顏色套用到其他活動")
            waitFor("需要補充或確認")                                   // the copied guests
            screen.onNodeWithText("建立 2 個活動").assertIsNotEnabled()
            screen.waitForIdle()
            screen.onAllNodesWithText("編輯")[0].performScrollTo().performClick()
            waitFor("我已確認標示「請確認」的欄位")
            click("我已確認標示「請確認」的欄位")
            screen.waitUntil(5_000) { runCatching { screen.onNodeWithText("建立 2 個活動").assertIsEnabled() }.isSuccess }
            click("建立 2 個活動")
            waitFor("已加入 2 個活動")
            assertEquals(listOf("部門會議", "專案討論"), titles())
            for (title in titles()) {
                assertTrue(created(title), "'colorId': '11'" in created(title) && "amy@example.com" in created(title))
            }
            assertTrue("'minutes': 30" in created("部門會議") && "'minutes': 10" in created("專案討論"))
        }
    }

    @Test
    fun theLastOneLeftCanStillBeEdited() {
        capture("2099-11-20\n0900 部門會議\n1030 客戶簡報").use {
            waitFor("me@example.com")
            screen.onAllNodesWithText("編輯")[0].performScrollTo().performClick()
            click("移除")
            screen.onNode(hasSetTextAction() and hasText("客戶簡報")).performTextReplacement("簡報")
            screen.waitUntil(5_000) { runCatching { screen.onNodeWithText("建立").assertIsEnabled() }.isSuccess }
            click("建立")
            waitFor("已加入 1 個活動")
            assertEquals(listOf("簡報"), titles())
        }
    }

    @Test
    fun settingsAreRememberedAndUsed() {
        ActivityScenario.launch(MainActivity::class.java).use {
            waitFor("已登入：me@example.com")
            click("設定")
            pick("預設活動長度", "90 分鐘")
            pick("預設提醒", "1 天前")
            pick("預設顏色", "羅勒綠")
            pick("時區", "Asia/Tokyo")
        }
        capture("2099-11-20 下午三點開會").use {
            waitFor("me@example.com")
            click("建立")
            waitFor("已加入 1 個活動")
            val event = created("開會")
            for (part in listOf("T16:30:00", "'minutes': 1440", "'colorId': '10'", "Asia/Tokyo")) assertTrue(event, part in event)
        }
    }

    @Test
    fun createsAnEventOverSeveralDays() {
        capture("2099-12-20 至 2099-12-22 員工旅遊").use {
            waitFor("me@example.com")
            screen.onNodeWithText("2099/12/22（週二）").assertExists()          // the end date field
            click("建立")
            waitFor("已加入 1 個活動")
            val event = created("員工旅遊")
            assertTrue(event, "'start': {'date': '2099-12-20'}" in event && "'end': {'date': '2099-12-23'}" in event)
        }
    }

    @Test
    fun pointsOutEventsAtTheSameTime() {
        server.callAttr(
            "add_existing", "team@group.calendar.google.com", "團隊週會",
            "2099-11-20T09:30:00+08:00", "2099-11-20T10:30:00+08:00",
        )
        capture("2099-11-20\n0900 部門會議\n1030 客戶簡報").use {
            waitFor("「團隊週會」（Team，11/20 09:30–10:30）")
            assertEquals(1, screen.onAllNodesWithText("⚠ 同一時段已有活動").fetchSemanticsNodes().size)
            click("建立 2 個活動")                      // only a warning: the events are still created
            waitFor("已加入 2 個活動")
        }
    }

    @Test
    fun movesAnEventInsteadOfCreatingAnother() {
        server.callAttr(
            "add_existing", "work@group.calendar.google.com", "管理會議",
            "2099-11-20T14:00:00+08:00", "2099-11-20T15:30:00+08:00",
        )
        capture("2099-11-27 10:00 管理會議").use {
            waitFor("行事曆已有類似的活動，是改時間嗎？")
            click("移動「管理會議」（Work，11/20 14:00–15:30）")
            waitFor("11:30")                                          // it keeps its length
            screen.waitUntil(5_000) { runCatching { screen.onNodeWithText("移動活動").assertIsEnabled() }.isSuccess }
            click("移動活動")
            waitFor("已移動 1 個活動")
            assertTrue(titles().isEmpty())
            assertTrue(server["existing"].toString(), "2099-11-27T10:00:00" in server["existing"].toString())
        }
    }

    @Test
    fun offersTheMapOnlyWhenThereIsAPlace() {
        capture("2099-11-20 下午三點在台北101開會").use {
            waitFor("台北101")
            assertEquals(1, screen.onAllNodesWithText("地圖").fetchSemanticsNodes().size)
            screen.onNodeWithText("台北101").performTextReplacement("")
            screen.waitForIdle()
            assertEquals(0, screen.onAllNodesWithText("地圖").fetchSemanticsNodes().size)
        }
    }

    /** Which account each event was created with, in order. */
    private fun creators() = Python.getInstance().builtins.callAttr("list", server["creators"]!!.callAttr("values"))
        .asList().map { it.toString() }

    @Test
    fun switchesBetweenAccounts() {
        access.toChoose = "amy@example.com"
        capture("2099-11-20 下午三點開會").use {
            waitFor("me@example.com")
            pick("要加入的行事曆", "Work")
            pick("Google 帳戶", "加入另一個帳戶…")
            waitFor("amy@example.com")
            screen.waitUntil(5_000) { runCatching { screen.onNodeWithText("建立").assertIsEnabled() }.isSuccess }
            click("建立")
            waitFor("已加入 1 個活動")
            assertEquals(listOf("amy-token"), creators())
        }
        capture("2099-11-21 下午三點開會").use {
            waitFor("amy@example.com")                                // the account used last
            pick("Google 帳戶", "me@example.com")
            waitFor("Work")                                           // the calendar used last with this account
            screen.waitUntil(5_000) { runCatching { screen.onNodeWithText("建立").assertIsEnabled() }.isSuccess }
            click("建立")
            waitFor("已加入 1 個活動")
            assertEquals(listOf("amy-token", "good-token"), creators())
        }
    }

    @Test
    fun asksWhichAccountInvitesTheGuests() {
        access.toChoose = "amy@example.com"
        capture("2099-11-20 下午三點開會 bob@example.com").use {
            waitFor("me@example.com")
            pick("Google 帳戶", "加入另一個帳戶…")
            waitFor("amy@example.com")
            click("我已確認標示「請確認」的欄位")
            screen.waitUntil(5_000) { runCatching { screen.onNodeWithText("建立").assertIsEnabled() }.isSuccess }
            click("建立")
            waitFor("來賓會收到由 amy@example.com 寄出的邀請", substring = true)
            assertTrue(titles().isEmpty())
            screen.onNodeWithText("寄送並建立").performClick()
            waitFor("已加入 1 個活動")
            assertEquals(listOf("amy-token"), creators())
        }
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
