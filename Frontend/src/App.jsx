// src/App.jsx
import { useState } from 'react';
import './App.css';

function App() {
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState('');

  const handleSearch = async () => {
    if (!query) return;
    setLoading(true);
    setStatus('Analyzing video...');

    try {
      // 1. Get the current active tab
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

      // 2. Early Exit if not a video
      const urlObj = new URL(tab.url);
      const videoId = urlObj.searchParams.get("v");

      if (!videoId) {
        setStatus("Error: Not a YouTube video.");
        setLoading(false);
        return;
      }

      // Payload: { url: string, query: string }
      const response = await fetch(process.env.BACKEND_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: tab.url, query: query })
      });

      const data = await response.json();

      if (data.result && data.result.length > 0) {
        const bestMatch = data.result[0];
        console.log("DEBUG: API Response Result[0]:", bestMatch);

        let timestamp = Number(bestMatch.start) + 5;
        console.log("DEBUG: Parsed Timestamp:", timestamp, "Type:", typeof timestamp);

        if (isNaN(timestamp)) {
          console.error("DEBUG: Timestamp is NaN! Original:", bestMatch.start);
          timestamp = 0; // Fallback
        }

        setStatus(`Jumping to ${timestamp.toFixed(2)}s...`);

        chrome.tabs.sendMessage(tab.id, {
          action: "SEEK_VIDEO",
          timestamp: timestamp
        }, (response) => {
          if (chrome.runtime.lastError) {
            console.error("DEBUG: Runtime Error:", chrome.runtime.lastError.message);
            setStatus(`Error: ${chrome.runtime.lastError.message} (Try reloading YouTube tab)`);
            return;
          }
          console.log("DEBUG: Content Script Response:", response);
          if (response && response.status === "Success") {
            setStatus(`Done! Seeked to ${timestamp}s`);
          } else {
            setStatus("Error: Video element not found?");
          }
        });
      } else {
        setStatus("No answer found.");
      }

    } catch (error) {
      console.error(error);
      // Show the actual error message to help debugging
      setStatus(`Error: ${error.message}`);
    }

    setLoading(false);
  };

  return (
    <div className="container">
      <h2>YT Search 🧠</h2>
      <div className="input-group">
        <input
          type="text"
          placeholder="Ask a question..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
        />
        <button onClick={handleSearch} disabled={loading}>
          {loading ? "..." : "🔍"}
        </button>
      </div>
      {status && <p className="status">{status}</p>}
    </div>
  );
}

export default App;