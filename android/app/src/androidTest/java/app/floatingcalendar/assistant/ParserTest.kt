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

@RunWith(AndroidJUnit4::class)
class ParserTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()

    @Test
    fun readsOneEvent() = runBlocking {
        val event = Parser.parse(instrumentation.targetContext, "明天下午三點在 302 會議室開會").single()
        assertEquals("開會", event.title)
        assertEquals("15:00", event.startTime)
        assertEquals("16:00", event.endTime)
        assertEquals("302 會議室", event.location)
        assertTrue("end_time" in event.defaulted)
    }

    /** The same file is checked by tests/test_api.py on Windows, so both apps read a text the same way. */
    @Test
    fun matchesTheCasesSharedWithWindows() = runBlocking {
        Parser.parse(instrumentation.targetContext, "")                       // starts Python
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
