import './FinancialDataPopup.css';

const KurioAiChat = ({
  chatMessage,
  setChatMessage,
  chatLoading,
  chatError,
  chatResponse,
  handleSendMessage,
  companyTicker = '',
  companyMatch = null,
}) => {
  const ticker = companyTicker.trim();
  const canAsk = Boolean(ticker) && !chatLoading;
  const placeholder = ticker
    ? 'Ask about any company (e.g. How much tax did Apple pay in 2025?)'
    : companyMatch?.symbols?.length > 1
      ? `Enter ${companyMatch.symbols.join(' or ')} to choose a share class`
      : 'Enter a ticker first';

  return (
    <div className="chat-section">
      {companyMatch && (
        <p className="company-match" role="status">{companyMatch.label}</p>
      )}
      <div className={`chat-input-wrapper${ticker ? '' : ' chat-input-wrapper--locked'}`}>
        <input
          type="text"
          className="chat-input"
          placeholder={placeholder}
          value={chatMessage}
          onChange={(e) => setChatMessage(e.target.value)}
          disabled={!canAsk}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              if (chatMessage.trim() && canAsk) {
                handleSendMessage(chatMessage, ticker);
              }
            }
          }}
        />
        <button
          className="chat-send-arrow"
          onClick={() => handleSendMessage(chatMessage, ticker)}
          disabled={!chatMessage.trim() || !canAsk}
          type="button"
          aria-label="Send question"
        />
      </div>

      {chatError && (
        <div className="chat-error">
          <p>{chatError}</p>
        </div>
      )}
      {chatResponse && (
        <div className="chat-response">
          <p>{chatResponse}</p>
        </div>
      )}
    </div>
  );
};

export default KurioAiChat;
