import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.services.error_intelligence import (  # noqa: E402
    MAX_FRAMES,
    ErrorIntelligence,
)

PYTHON_TRACEBACK = """Traceback (most recent call last):
  File "C:\\project\\app\\routes.py", line 42, in handle
    return service.run()
  File "C:\\project\\app\\service.py", line 17, in run
    return helper(value)
  File "C:\\project\\venv\\Lib\\site-packages\\requests\\api.py", line 71, in get
    return request("get", url)
ValueError: invalid value for helper
"""

PYTHON_CHAINED = """Traceback (most recent call last):
  File "C:\\project\\app\\a.py", line 1, in first
    raise KeyError("x")
KeyError: 'x'

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "C:\\project\\app\\b.py", line 9, in second
    int("nope")
ValueError: invalid literal for int()
"""

SYNTAX_ERROR = """  File "C:\\project\\app\\broken.py", line 3
    def broken(:
              ^
SyntaxError: invalid syntax
"""

FLASK_ERROR = """Traceback (most recent call last):
  File "C:\\project\\app\\routes\\agent_routes.py", line 10, in get_run
    run = _owned_run(run_id, user.id)
  File "C:\\project\\venv\\Lib\\site-packages\\werkzeug\\exceptions.py", line 1, in raise
    raise NotFound()
werkzeug.exceptions.NotFound: 404 Not Found: The requested URL was not found on the server.
"""

JS_ERROR = """Uncaught TypeError: Cannot read properties of undefined (reading 'map')
    at MessageList (http://localhost:5173/src/components/MessageList.jsx:24:18)
    at renderWithHooks (http://localhost:5173/node_modules/react-dom/cjs/react-dom.development.js:16305:29)
    at mountIndeterminateComponent (http://localhost:5173/node_modules/react-dom/cjs/react-dom.development.js:20074:13)
"""

NODE_ERROR = """node:internal/modules/cjs/loader:1147
  throw err;
  ^

Error: Cannot find module './missing'
    at Module._resolveFilename (node:internal/modules/cjs/loader:1144:15)
    at Object.<anonymous> (C:\\project\\server.js:3:1)
"""

REACT_ERROR = """Error: Objects are not valid as a React child
    at AgentCard (http://localhost:5173/src/components/agents/AgentCard.jsx:12:9)
    at renderWithHooks (http://localhost:5173/node_modules/react-dom/cjs/react-dom.development.js:16305:29)

The above error occurred in the <AgentCard> component:
    at AgentCard (http://localhost:5173/src/components/agents/AgentCard.jsx:12:9)
"""


class ErrorIntelligenceTests(unittest.TestCase):
    def test_python_traceback(self):
        parsed = ErrorIntelligence.parse(PYTHON_TRACEBACK)

        self.assertEqual(parsed.language, "python")
        self.assertEqual(parsed.error_type, "ValueError")
        self.assertEqual(parsed.message, "invalid value for helper")
        self.assertEqual(len(parsed.frames), 3)
        self.assertEqual(
            [frame.function for frame in parsed.project_frames],
            ["handle", "run"],
        )
        self.assertEqual(parsed.project_frames[0].line, 42)
        self.assertEqual(
            [frame.file for frame in parsed.internal_frames],
            ["C:\\project\\venv\\Lib\\site-packages\\requests\\api.py"],
        )
        self.assertIn("ValueError", parsed.summary())
        self.assertEqual(parsed.to_dict()["metadata"]["frame_count"], 3)

    def test_chained_python_exception_uses_final_cause(self):
        parsed = ErrorIntelligence.parse(PYTHON_CHAINED)
        self.assertEqual(parsed.error_type, "ValueError")
        self.assertEqual(parsed.message, "invalid literal for int()")
        self.assertEqual(len(parsed.frames), 2)

    def test_python_syntax_error(self):
        parsed = ErrorIntelligence.parse(SYNTAX_ERROR)
        self.assertEqual(parsed.language, "python")
        self.assertEqual(parsed.error_type, "SyntaxError")
        self.assertEqual(parsed.message, "invalid syntax")
        self.assertEqual(parsed.frames[0].line, 3)

    def test_flask_werkzeug_error(self):
        parsed = ErrorIntelligence.parse(FLASK_ERROR)
        self.assertEqual(parsed.language, "flask")
        self.assertEqual(parsed.error_type, "werkzeug.exceptions.NotFound")
        self.assertIn("404 Not Found", parsed.message)
        self.assertEqual(len(parsed.project_frames), 1)

    def test_javascript_error(self):
        parsed = ErrorIntelligence.parse(JS_ERROR)
        self.assertEqual(parsed.language, "javascript")
        self.assertEqual(parsed.error_type, "TypeError")
        self.assertIn("reading 'map'", parsed.message)
        self.assertEqual(len(parsed.frames), 3)
        self.assertEqual(parsed.frames[0].function, "MessageList")
        self.assertEqual(parsed.frames[0].line, 24)
        self.assertEqual(parsed.frames[0].column, 18)
        self.assertTrue(parsed.frames[1].internal)
        self.assertEqual(len(parsed.project_frames), 1)

    def test_node_error(self):
        parsed = ErrorIntelligence.parse(NODE_ERROR)
        self.assertEqual(parsed.language, "node")
        self.assertEqual(parsed.error_type, "Error")
        self.assertEqual(parsed.message, "Cannot find module './missing'")
        self.assertTrue(parsed.frames[0].internal)
        self.assertFalse(parsed.frames[1].internal)

    def test_react_component_error(self):
        parsed = ErrorIntelligence.parse(REACT_ERROR)
        self.assertEqual(parsed.language, "react")
        self.assertEqual(parsed.component, "AgentCard")
        self.assertEqual(parsed.error_type, "Error")
        self.assertIn("Objects are not valid", parsed.message)

    def test_empty_input(self):
        with self.assertRaises(ValueError):
            ErrorIntelligence.parse("   ")

    def test_frames_are_bounded_and_deduplicated(self):
        repeated = "\n".join(
            '    at same (http://localhost:5173/src/app.jsx:1:1)'
            for _ in range(200)
        )
        parsed = ErrorIntelligence.parse(
            "TypeError: boom\n" + repeated
        )
        self.assertEqual(len(parsed.frames), 1)

        many = "\n".join(
            f'    at fn{i} (http://localhost:5173/src/file{i}.jsx:{i}:1)'
            for i in range(100)
        )
        parsed = ErrorIntelligence.parse("TypeError: boom\n" + many)
        self.assertEqual(len(parsed.frames), MAX_FRAMES)

    def test_input_is_bounded(self):
        parsed = ErrorIntelligence.parse(
            "TypeError: boom\n" + ("x" * 50000)
        )
        self.assertTrue(parsed.metadata["truncated"])


if __name__ == "__main__":
    unittest.main()
