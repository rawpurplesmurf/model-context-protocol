import { useState, useRef, useEffect } from 'react'
import './App.css'

function App() {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [sessionId] = useState(`session-${Date.now()}`)
  const [mcpSteps, setMcpSteps] = useState([])
  const [showWorkflow, setShowWorkflow] = useState(true)


  const messagesEndRef = useRef(null)

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }

  useEffect(() => {
    scrollToBottom()
  }, [messages])

  const addMcpStep = (step, status = 'active') => {
    setMcpSteps(prev => [...prev, { ...step, status, timestamp: Date.now() }])
  }

  const updateLastMcpStep = (status, data = {}) => {
    setMcpSteps(prev => {
      const updated = [...prev]
      if (updated.length > 0) {
        updated[updated.length - 1] = { ...updated[updated.length - 1], status, ...data }
      }
      return updated
    })
  }

  const addDataToLastStep = (dataType, data) => {
    setMcpSteps(prev => {
      const updated = [...prev]
      if (updated.length > 0) {
        const lastStep = updated[updated.length - 1]
        if (!lastStep.data) lastStep.data = {}
        lastStep.data[dataType] = data
      }
      return updated
    })
  }

  const sendMessage = async (e) => {
    e.preventDefault()
    if (!input.trim() || isLoading) return

    const userMessage = input.trim()
    setInput('')
    
    // Reset MCP steps for new interaction
    setMcpSteps([])
    
    // Add user message
    setMessages(prev => [...prev, { role: 'user', content: userMessage }])
    setIsLoading(true)

    // Step 1: User input received
    addMcpStep({ 
      id: 1, 
      name: 'User Input Received', 
      description: `Processing message: "${userMessage.substring(0, 50)}${userMessage.length > 50 ? '...' : ''}"`
    }, 'completed')

    try {
      // Step 2: HTTP Request to MCP Client
      const requestPayload = {
        message: userMessage,
        session_id: sessionId
      }
      
      addMcpStep({ 
        id: 2, 
        name: 'UI → MCP Client', 
        description: 'POST http://localhost:8001/chat'
      })

      const startTime = performance.now()
      
      const response = await fetch('http://localhost:8001/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(requestPayload)
      })
      const endTime = performance.now()

      if (!response.ok) {
        updateLastMcpStep('error')
        throw new Error(`HTTP error! status: ${response.status}`)
      }

      const data = await response.json()
      updateLastMcpStep('completed')
      
      // Step 3: Wait briefly then fetch comprehensive MCP interaction data
      // Small delay to ensure all debug data is captured
      await new Promise(resolve => setTimeout(resolve, 100))
      
      try {
        const mcpFlowResponse = await fetch('http://localhost:8001/debug/mcp-flow')
        if (mcpFlowResponse.ok) {
          const mcpFlowData = await mcpFlowResponse.json()
          
          // Debug: Log what we actually received
          console.log('🔍 MCP Flow Data:', mcpFlowData)
          console.log('🔍 Tool calls:', mcpFlowData.tool_calls)
          console.log('🔍 Ollama calls:', mcpFlowData.ollama_calls)
          
          // Combine and sort all interactions by timestamp for chronological order
          const allInteractions = []
          
          // Add Ollama calls
          if (mcpFlowData.ollama_calls && mcpFlowData.ollama_calls.length > 0) {
            console.log('✅ Found Ollama calls:', mcpFlowData.ollama_calls.length)
            mcpFlowData.ollama_calls.forEach((call, index) => {
              allInteractions.push({
                timestamp: call.timestamp,
                type: 'ollama',
                id: 10 + index,
                name: `Client → Ollama LLM`,
                description: `${call.method} ${call.url}`,
                data: {
                  model: call.request_payload?.model || 'unknown',
                  prompt_preview: call.full_prompt?.substring(0, 300) + '...',
                  response_preview: call.generated_text?.substring(0, 300) + '...',
                  duration: `${call.duration_ms}ms`,
                  full_request: call.request_payload,
                  full_response: call.response_payload
                }
              })
            })
          } else {
            console.log('❌ No Ollama calls found')
          }
          
          // Add tool calls
          if (mcpFlowData.tool_calls && mcpFlowData.tool_calls.length > 0) {
            console.log('✅ Found tool calls:', mcpFlowData.tool_calls.length)
            mcpFlowData.tool_calls.forEach((call, index) => {
              allInteractions.push({
                timestamp: call.timestamp,
                type: 'tool',
                id: 20 + index,
                name: `Client → Server (${call.tool_name})`,
                description: `${call.method} ${call.url}`,
                data: {
                  tool_name: call.tool_name,
                  request: call.request_payload,
                  response: call.response_payload,
                  duration: `${call.duration_ms}ms`
                }
              })
            })
          }
          
          // Sort by timestamp and add to workflow in chronological order
          allInteractions.sort((a, b) => new Date(a.timestamp) - new Date(b.timestamp))
          
          allInteractions.forEach((interaction, index) => {
            addMcpStep({
              id: 3 + index,
              name: interaction.name,
              description: interaction.description,
              data: interaction.data
            }, 'completed')
          })
        } else {
          console.log('❌ MCP flow endpoint not available:', mcpFlowResponse.status)
        }
      } catch (error) {
        console.warn('Could not fetch MCP flow data:', error)
      }

      // Final step: Response complete
      addMcpStep({ 
        id: 20, 
        name: 'Response Generated', 
        description: 'Final response ready'
      }, 'completed')
      
      // Add assistant response
      setMessages(prev => [...prev, { 
        role: 'assistant', 
        content: data.response,
        tools_used: data.tools_used || [],
        timestamp: Date.now()
      }])
    } catch (error) {
      console.error('Error:', error)
      updateLastMcpStep('error')
      setMessages(prev => [...prev, { 
        role: 'error', 
        content: `Error: ${error.message}. Make sure the MCP client is running on port 8001.`
      }])
    } finally {
      setIsLoading(false)
    }
  }

  const clearChat = () => {
    setMessages([])
  }

  return (
    <div className="app">
      <header className="header">
        <div className="header-content">
          <h1>🤖 MCP Chat</h1>
          <p>Model Context Protocol - Network Tools Assistant</p>
        </div>
        <div className="header-controls">
          <button 
            onClick={() => setShowWorkflow(!showWorkflow)} 
            className={`workflow-toggle ${showWorkflow ? 'active' : ''}`}
          >
            {showWorkflow ? '🔍 Hide Workflow' : '🔍 Show Workflow'}
          </button>

          {messages.length > 0 && (
            <button onClick={clearChat} className="clear-btn">
              Clear Chat
            </button>
          )}
        </div>
      </header>

      <div className="chat-container">

        {messages.length === 0 && (
          <div className="welcome">
            <h2>Welcome to MCP Chat!</h2>
            <p>Ask me anything! I can help with time queries, network diagnostics, and general conversation.</p>
            <div className="try-examples">
              <h3>Try these examples:</h3>
              <div className="example-buttons">
                <button 
                  className="example-btn"
                  onClick={() => setInput("What time is it?")}
                >
                  🕐 What time is it?
                </button>
                <button 
                  className="example-btn"
                  onClick={() => setInput("Can you ping google.com?")}
                >
                  🏓 Can you ping google.com?
                </button>
                <button 
                  className="example-btn"
                  onClick={() => setInput("Hello there!")}
                >
                  💬 Hello there!
                </button>
              </div>
            </div>
          </div>
        )}

        {messages.map((msg, idx) => (
          <div key={idx} className={`message ${msg.role}`}>
            <div className="message-header">
              <span className="message-role">
                {msg.role === 'user' ? '👤 You' : msg.role === 'error' ? '⚠️ Error' : '🤖 Assistant'}
              </span>
              {msg.tools_used && msg.tools_used.length > 0 && (
                <span className="tools-badge">
                  🔧 MCP Tools: {msg.tools_used.join(', ')}
                </span>
              )}
            </div>
            <div className="message-content">
              {msg.content}
            </div>
            {msg.role === 'assistant' && showWorkflow && mcpSteps.length > 0 && (
              <div className="mcp-workflow">
                <div className="workflow-header">
                  <h3>🔄 MCP Workflow & Data Exchange for this message</h3>
                  <div className="workflow-stats">
                    <span className="stat-item">
                      📊 {mcpSteps.length} Steps
                    </span>
                    <span className="stat-item">
                      ⚡ {mcpSteps.filter(step => step.status === 'completed').length}/{mcpSteps.length} Complete
                    </span>
                  </div>
                </div>
                <div className="workflow-steps">
                  {mcpSteps.map((step, idx) => (
                    <div key={idx} className="flow-step">
                      <div className="flow-step-header">
                        <h4>{step.id}. {step.name}</h4>
                        <span className="flow-description">{step.description}</span>
                      </div>
                      
                      {step.data && (
                        <div className="flow-section">
                          <div className="flow-details">
                            <strong>Data:</strong>
                            <pre className="flow-payload">{JSON.stringify(step.data, null, 2)}</pre>
                          </div>
                        </div>
                      )}
                      
                      {idx < mcpSteps.length - 1 && (
                        <div className="flow-arrow">
                          <div className="arrow-line"></div>
                          <div className="arrow-head">↓</div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        ))}

        {isLoading && (
          <div className="message assistant loading">
            <div className="message-header">
              <span className="message-role">🤖 Assistant</span>
            </div>
            <div className="message-content">
              <span className="loading-dots">Thinking</span>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      <form onSubmit={sendMessage} className="input-form">
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask me anything..."
          className="message-input"
          disabled={isLoading}
          autoFocus
        />
        <button 
          type="submit" 
          disabled={isLoading || !input.trim()}
          className="send-btn"
        >
          {isLoading ? '⏳' : '📤'}
        </button>
      </form>
    </div>
  )
}

export default App

