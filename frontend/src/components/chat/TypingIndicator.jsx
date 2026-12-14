export default function TypingIndicator() {
  return (
    <div className="mx-auto flex max-w-3xl items-center
      gap-3 px-4 py-5 text-sm text-gray-400">
      <div className="flex gap-1">
        <span className="h-2 w-2 animate-bounce rounded-full
          bg-blue-400" />
        <span className="h-2 w-2 animate-bounce rounded-full
          bg-blue-400 [animation-delay:150ms]" />
        <span className="h-2 w-2 animate-bounce rounded-full
          bg-blue-400 [animation-delay:300ms]" />
      </div>
      ChatGenius AI is thinking...
    </div>
  );
}