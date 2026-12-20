import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import Config  # noqa: E402

Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
Config.JWT_SECRET_KEY = "test-jwt-secret-key-for-unit-tests"
Config.SECRET_KEY = "test-secret-key"

from app.agents.ai_router import UnifiedAIRouter  # noqa: E402
from app.agents.multi_agent.agent_context import AgentContext  # noqa: E402
from app.agents.multi_agent.specialized.document_agent import (  # noqa: E402
    DocumentAgent,
)
from app.agents.multi_agent.specialized.knowledge_agent import (  # noqa: E402
    KnowledgeAgent,
    candidate_entity_names,
)


def context(message="hello", **metadata):
    return AgentContext(
        user_id=1,
        conversation_id=7,
        message=message,
        metadata=metadata,
    )


def uploaded(file_id, name):
    return SimpleNamespace(id=file_id, original_filename=name)


class DocumentAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = DocumentAgent()

    def test_registration(self):
        self.assertEqual(
            self.agent.config.display_name, "Document Agent"
        )
        for capability in (
            "document_extraction",
            "summarization",
            "report_generation",
            "document_comparison",
            "entity_extraction",
            "citation_generation",
        ):
            self.assertIn(capability, self.agent.capabilities)
        self.assertIn("documents", self.agent.config.permissions)

    def test_no_documents_fails_safely(self):
        with patch.object(self.agent, "_attached_files", return_value=[]), \
             patch.object(self.agent, "_document_context", return_value=""):
            result = self.agent.run(context("summarize this"))

        self.assertFalse(result.success)
        self.assertIn("No relevant documents", result.error)

    def test_answers_with_citations(self):
        files = [uploaded(1, "report.pdf")]
        with patch.object(self.agent, "_attached_files", return_value=files), \
             patch.object(self.agent, "_document_context", return_value="Revenue grew 12%."), \
             patch.object(
                 UnifiedAIRouter,
                 "generate",
                 return_value={"answer": "Revenue grew 12% [1].", "provider": "gemini"},
             ) as router:
            result = self.agent.run(context("how much did revenue grow?"))

        self.assertTrue(result.success)
        self.assertEqual(result.tools_used, ["document_rag"])
        self.assertEqual(
            result.data["sources"],
            [{"title": "report.pdf", "document_id": 1}],
        )
        prompt = router.call_args[0][0]
        self.assertIn("Revenue grew 12%.", prompt)
        self.assertIn("[1] report.pdf", prompt)

    def test_compares_multiple_documents(self):
        files = [uploaded(1, "a.pdf"), uploaded(2, "b.pdf")]
        comparison = {
            "overview": "They overlap but differ.",
            "similarities": [{"topic": "Both mention X"}],
            "differences": ["A is longer"],
            "conflicts": [],
            "missing_information": [],
            "recommendations": ["Read both"],
            "compared_documents": [],
        }
        with patch.object(self.agent, "_attached_files", return_value=files), \
             patch.object(self.agent, "_document_context", return_value="excerpt"), \
             patch.object(self.agent, "_file_text", side_effect=["alpha", "beta"]), \
             patch.object(self.agent, "_compare_documents", return_value=comparison) as compare:
            result = self.agent.run(context("compare the documents"))

        self.assertTrue(result.success)
        self.assertEqual(result.tools_used, ["document_comparison"])
        self.assertIn("## Document comparison", result.answer)
        self.assertIn("They overlap but differ.", result.answer)
        self.assertIn("Both mention X", result.answer)
        self.assertEqual(len(result.data["sources"]), 2)
        self.assertEqual(len(compare.call_args[0][0]), 2)

    def test_compare_with_one_document_falls_back_to_rag(self):
        files = [uploaded(1, "a.pdf"), uploaded(2, "b.pdf")]
        with patch.object(self.agent, "_attached_files", return_value=files), \
             patch.object(self.agent, "_document_context", return_value="excerpt"), \
             patch.object(self.agent, "_file_text", side_effect=["alpha", ""]), \
             patch.object(
                 UnifiedAIRouter,
                 "generate",
                 return_value={"answer": "RAG answer.", "provider": "gemini"},
             ):
            result = self.agent.run(context("compare the documents"))

        self.assertEqual(result.tools_used, ["document_rag"])
        self.assertEqual(result.answer, "RAG answer.")

    def test_extracts_entities_and_relationships(self):
        extraction = {
            "entities": [{"name": "Alice", "entity_type": "PERSON"}],
            "relationships": [
                {
                    "source": "Alice",
                    "target": "Acme",
                    "relationship_type": "WORKS_AT",
                }
            ],
        }
        with patch.object(self.agent, "_attached_files", return_value=[]), \
             patch.object(self.agent, "_document_context", return_value="Alice works at Acme."), \
             patch(
                 "app.services.knowledge_graph_service.extract_entities_and_relationships",
                 return_value=extraction,
             ):
            result = self.agent.run(
                context("extract entities and relationships")
            )

        self.assertTrue(result.success)
        self.assertEqual(result.tools_used, ["entity_extraction"])
        self.assertIn("Extracted 1 entities", result.answer)
        self.assertIn("Alice → Acme", result.answer)
        self.assertEqual(len(result.data["entities"]), 1)


class KnowledgeAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = KnowledgeAgent()

    def test_registration(self):
        self.assertEqual(
            self.agent.config.display_name, "Knowledge Agent"
        )
        self.assertIn("graph_lookup", self.agent.capabilities)
        self.assertIn("graph_search", self.agent.config.supported_tools)

    def test_candidate_entity_names(self):
        self.assertEqual(
            candidate_entity_names(
                'What did Alice say about "Acme Corp" in Paris?'
            ),
            ["Acme Corp", "Alice", "Paris"],
        )
        self.assertEqual(candidate_entity_names("what is this"), [])

    def test_queries_graph_and_chunks(self):
        entities = [
            {"id": 1, "name": "Alice", "entity_type": "PERSON"}
        ]
        connections = {
            "entity": {"id": 1, "name": "Alice"},
            "connections": [
                {
                    "relationship_type": "WORKS_AT",
                    "description": "Alice works at Acme",
                    "entity": {"id": 2, "name": "Acme"},
                }
            ],
        }
        retrieved = [
            {
                "chunk": SimpleNamespace(
                    uploaded_file_id=5,
                    chunk_index=0,
                    content="Alice works at Acme.",
                ),
                "relevance": 0.9,
            }
        ]
        with patch.object(self.agent, "_search_entities", return_value=entities), \
             patch.object(self.agent, "_entity_connections", return_value=connections), \
             patch.object(self.agent, "_search_chunks", return_value=retrieved), \
             patch.object(self.agent, "_file_names", return_value={5: "report.pdf"}), \
             patch.object(
                 UnifiedAIRouter,
                 "generate",
                 return_value={"answer": "Alice works at Acme [1].", "provider": "gemini"},
             ) as router:
            result = self.agent.run(
                context(
                    "Where does Alice work?",
                    knowledge_base_id=3,
                )
            )

        self.assertTrue(result.success)
        self.assertIn("knowledge_retrieval", result.tools_used)
        self.assertIn("graph_search", result.tools_used)
        self.assertEqual(
            result.data["sources"],
            [{"title": "report.pdf", "document_id": 5}],
        )
        self.assertEqual(len(result.data["entities"]), 1)
        self.assertEqual(len(result.data["connections"]), 1)
        prompt = router.call_args[0][0]
        self.assertIn("Knowledge graph", prompt)
        self.assertIn("WORKS_AT", prompt)
        self.assertIn("[1] (file 5, chunk 0)", prompt)

    def test_extraction_intent(self):
        retrieved = [
            {
                "chunk": SimpleNamespace(
                    uploaded_file_id=5, chunk_index=0, content="Alice at Acme."
                ),
                "relevance": 0.8,
            }
        ]
        with patch.object(self.agent, "_search_entities", return_value=[]), \
             patch.object(self.agent, "_entity_connections", return_value={}), \
             patch.object(self.agent, "_search_chunks", return_value=retrieved), \
             patch.object(self.agent, "_file_names", return_value={}), \
             patch.object(
                 self.agent,
                 "_extract_entities",
                 return_value={
                     "entities": [{"name": "Alice"}],
                     "relationships": [],
                 },
             ), \
             patch.object(
                 UnifiedAIRouter,
                 "generate",
                 return_value={"answer": "Summary.", "provider": "gemini"},
             ):
            result = self.agent.run(
                context(
                    "extract entities from these documents",
                    knowledge_base_id=3,
                )
            )

        self.assertIn("entity_extraction", result.tools_used)
        self.assertIn("Extracted entities", result.answer)
        self.assertEqual(result.data["extraction"]["entities"][0]["name"], "Alice")

    def test_falls_back_to_conversation_documents(self):
        with patch(
            "app.services.retrieval_service.build_conversation_document_context",
            return_value="Excerpt about taxes.",
        ), patch.object(
            UnifiedAIRouter,
            "generate",
            return_value={"answer": "Taxes are explained.", "provider": "gemini"},
        ):
            result = self.agent.run(context("explain the taxes section"))

        self.assertTrue(result.success)
        self.assertEqual(result.tools_used, ["knowledge_retrieval"])

    def test_no_evidence_fails(self):
        with patch.object(self.agent, "_search_entities", return_value=[]), \
             patch.object(self.agent, "_search_chunks", return_value=[]):
            result = self.agent.run(
                context("unknown topic", knowledge_base_id=3)
            )

        self.assertFalse(result.success)
        self.assertIn("No knowledge base content", result.error)


if __name__ == "__main__":
    unittest.main()
