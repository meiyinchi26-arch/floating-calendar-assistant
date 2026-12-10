package app.floatingcalendar.assistant

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.chaquo.python.PyObject
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.time.LocalDate
import java.time.LocalTime

@RunWith(AndroidJUnit4::class)
class ParserTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val core = Core(instrumentation.targetContext)

    @Test
    fun theMapLinkIsTheOneOfTheSharedCode() = runBlocking {
        core.parse("明天開會") // starts Python
        val maps = Python.getInstance().getModule("core.services.maps")
        for (place in listOf("台北 101", "  Room 302,   Taipei & Co ", "62500")) {
            assertEquals(maps.callAttr("maps_url", place).toString(), mapsUrl(place))
        }
        assertEquals(null, mapsUrl("   "))
    }

    @Test
    fun readsOneEvent() = runBlocking {
        val (event, check) = core.parse("明天下午三點在 302 會議室開會").single()
        assertEquals("開會", event.title)
        assertEquals(LocalTime.of(15, 0), event.start)
        assertEquals(LocalTime.of(16, 0), event.end)
        assertTrue(check.valid)
        assertEquals("302 會議室", event.location)
        assertTrue("end_time" in event.defaulted)
    }

    @Test
    fun theEndFollowsTheStartUntilTheUserChangesIt() = runBlocking {
        val draft = core.parse("2099-11-20 下午三點開會").single().first
        val later = draft.withStart(LocalTime.of(17, 30))
        assertEquals(LocalTime.of(18, 30), later.end)
        assertEquals(null, draft.withStart(LocalTime.of(23, 30)).end)                    // would pass midnight
        val own = draft.withEnd(LocalTime.of(20, 0)).withStart(LocalTime.of(17, 30))
        assertEquals(LocalTime.of(20, 0), own.end)
        assertTrue(core.check(later).valid)
        assertTrue("end_time" in core.check(own.withEnd(LocalTime.of(9, 0))).invalidFields)
    }

    @Test
    fun anEventOverSeveralDays() = runBlocking {
        val (draft, check) = core.parse("2099-12-20 09:00 到 2099-12-22 17:00 研習營").single()
        assertEquals(LocalDate.of(2099, 12, 22) to LocalTime.of(17, 0), draft.endDate to draft.end)
        assertTrue(check.valid)
        val untilTomorrow = core.parse("2099-12-20 下午3點 開會").single().first.withEndDate(LocalDate.of(2099, 12, 21))
        assertEquals(null, untilTomorrow.end)                                    // one hour would end on day one
        assertTrue("end_time" in core.check(untilTomorrow).invalidFields)
        assertTrue(core.check(untilTomorrow.withEnd(LocalTime.of(10, 0))).valid)  // 10:00 the next day
        assertEquals(null, untilTomorrow.withEndDate(LocalDate.of(2099, 12, 20)).endDate)
        assertTrue("end_date" in core.check(untilTomorrow.copy(endDate = LocalDate.of(2099, 12, 19))).invalidFields)
    }

    @Test
    fun theSettingsAreUsed() = runBlocking {
        val prefs = Prefs.DEFAULT.copy(duration = 90, reminder = 30, colorId = "11")
        val draft = core.parse("2099-11-20 下午三點開會", prefs).single().first
        assertEquals(LocalTime.of(16, 30), draft.end)
        assertEquals(LocalTime.of(19, 0), draft.withStart(LocalTime.of(17, 30)).end)
        assertEquals(30 to "11", draft.reminder to draft.colorId)
    }

    @Test
    fun defaultsAndColorsMatchTheSharedCode() = runBlocking {
        core.parse("")                       // starts Python
        val config = Python.getInstance().getModule("core.config")
        fun number(name: String) = config[name]!!.toInt()
        assertEquals(
            Prefs.DEFAULT,
            Prefs(config["DEFAULT_TIMEZONE"].toString(), number("DEFAULT_DURATION_MINUTES"), number("DEFAULT_REMINDER_MINUTES"), ""),
        )
        assertEquals(config["APP_VERSION"].toString(), BuildConfig.VERSION_NAME)
        val colors = Python.getInstance().getModule("core.models.event_colors")["EVENT_COLORS"]!!.asList().map { it.asList() }
        assertEquals(
            colors.map { it[0].toString() to it[2].toString() },
            EVENT_COLORS.mapIndexed { i, c -> if (i == 0) "" to "" else "$i" to "#%06x".format(c) },
        )
        assertEquals(colors.size, instrumentation.targetContext.resources.getStringArray(R.array.event_colors).size)
    }

    /** The same file is checked by tests/test_api.py on Windows, so both apps read a text the same way. */
    @Test
    fun matchesTheCasesSharedWithWindows() = runBlocking {
        core.parse("")                       // starts Python
        val file = instrumentation.context.assets.open("parse_cases.json").bufferedReader().readText()
        val json = Python.getInstance().getModule("json")
        val api = Python.getInstance().getModule("core.api")
        val cases = json.callAttr("loads", file).asList()
        assertTrue("only ${cases.size} cases", cases.size >= 30)
        for (case in cases) {
            fun field(name: String): PyObject = case.callAttr("__getitem__", name)
            val actual = json.callAttr("loads", api.callAttr("parse", field("text"), field("now")))
            assertEquals(field("text").toString(), field("expected"), actual)
        }
    }
}
