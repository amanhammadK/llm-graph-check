"use client";
import { useChat } from 'ai/react';
import { motion } from 'framer-motion';
import { Sparkles, Send } from 'lucide-react';

export default function ChatDashboard() {
  const { messages, input, handleInputChange, handleSubmit } = useChat();
  return (
    <div className="flex h-screen bg-black/95 text-white items-center justify-center p-4">
      <div className="absolute inset-0 bg-gradient-to-tr from-purple-900/20 via-black to-blue-900/20" />
      <motion.div 
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        className="w-full max-w-4xl h-[80vh] flex flex-col backdrop-blur-xl bg-white/5 border border-white/10 rounded-3xl overflow-hidden shadow-2xl relative z-10"
      >
        <div className="p-6 border-b border-white/10 flex items-center gap-3">
          <div className="p-2 bg-gradient-to-tr from-blue-500 to-purple-500 rounded-xl">
             <Sparkles className="w-6 h-6 text-white" />
          </div>
          <div>
             <h1 className="text-2xl font-bold bg-clip-text text-transparent bg-gradient-to-r from-blue-400 to-purple-400">
               Langchain Workflow Blueprint Magic SaaS
             </h1>
             <p className="text-sm text-gray-400">A fully functional AI product, ready to monetize.</p>
          </div>
        </div>
        
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {messages.length === 0 && (
             <div className="h-full flex items-center justify-center text-gray-500 text-lg">
                Send a message to watch the magic happen...
             </div>
          )}
          {messages.map(m => (
            <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
               <div className={`max-w-[80%] rounded-2xl p-4 ${m.role === 'user' ? 'bg-blue-600/50 text-white border border-blue-500/30' : 'bg-white/10 text-gray-100 border border-white/5'}`}>
                 {m.content}
               </div>
            </div>
          ))}
        </div>
        
        <div className="p-4 border-t border-white/10 bg-black/20">
          <form onSubmit={handleSubmit} className="flex gap-2">
            <input
              value={input}
              onChange={handleInputChange}
              className="flex-1 bg-white/5 border border-white/10 rounded-xl px-4 py-3 text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-purple-500/50"
              placeholder="Ask the AI anything..."
            />
            <button type="submit" className="bg-gradient-to-r from-blue-600 to-purple-600 hover:from-blue-500 hover:to-purple-500 transition-all rounded-xl px-6 py-3 flex items-center justify-center shadow-lg hover:shadow-purple-500/25">
              <Send className="w-5 h-5 text-white" />
            </button>
          </form>
        </div>
      </motion.div>
    </div>
  );
}