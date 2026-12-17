"""Script to update orchestrator.py with memory integration (line-based)."""
import re

with open("app/agents/orchestrator.py", "r") as f:
    lines = f.readlines()


def find_line(pattern):
    for i, line in enumerate(lines):
        if re.search(pattern, line):
            return i
    return -1


proc_start = find_line(r"def process\(self")

print(f"process at line {proc_start+1}")

# Replace the docstring line (proc_start + 4, 0-indexed)
doc_idx = proc_start + 4
lines[doc_idx] = '''        """Main entry point for agent processing.

        When agent mode is active, saved cross-conversation memories are
        prepended to the planning context so the agent reasons with knowledge
        from prior conversations.
        """
'''

# Insert memory_context line right after the docstring (now ends at doc_idx + 5)
insert_idx = doc_idx + 6
lines.insert(insert_idx, '        memory_context = self._load_memory_context()\n')

# Now fix the three call sites within the process method
for i in range(insert_idx, min(insert_idx + 25, len(lines))):
    if 'return self._ai_only_path(message, classification, provider)\n' == lines[i]:
        lines[i] = '            return self._ai_only_path(message, classification, provider,\n'
        lines.insert(i + 1, '                                      memory_context)\n')
        break

for i in range(insert_idx, min(insert_idx + 25, len(lines))):
    if 'return self._generate_final_answer(message, execution_results,\n' == lines[i]:
        lines[i] = '            return self._generate_final_answer(message, execution_results,\n'
        lines.insert(i + 1, '                                                classification,\n'
                         '                                                memory_context=memory_context)\n')
        break

for i in range(insert_idx, min(insert_idx + 25, len(lines))):
    if 'return self._iterative_path(message, execution_results,\n' == lines[i]:
        lines[i] = '            return self._iterative_path(message, execution_results,\n'
        lines.insert(i + 1, '                                          classification, reflection,\n'
                         '                                          memory_context=memory_context)\n')
        break

with open("app/agents/orchestrator.py", "w") as f:
    f.writelines(lines)

print("Part 1 complete")

