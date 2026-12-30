import { useEffect, useState, createContext, useContext, useRef } from 'react';
import { useAuth } from './AuthContext';
import api from '../services/api';

const WebSocketContext = createContext(null);

/**
 * Derives the WebSocket base URL from the Vite API URL env variable.
 * e.g. "http://localhost:8000/api" → "ws://localhost:8000"
 *      "https://api.example.com/api" → "wss://api.example.com"
 */
function getWsBaseUrl() {
    const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000/api';
    try {
        const parsed = new URL(apiUrl);
        const wsProtocol = parsed.protocol === 'https:' ? 'wss:' : 'ws:';
        return `${wsProtocol}//${parsed.host}`;
    } catch {
        // Fallback for relative URLs or parse failures
        const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        return `${wsProtocol}//${window.location.host}`;
    }
}

export function WebSocketProvider({ children }) {
    const [alerts, setAlerts] = useState([]);
    const { user } = useAuth();
    const reconnectTimeoutRef = useRef(null);

    useEffect(() => {
        if (!user) return;

        let isMounted = true;
        let ws = null;

        const connect = async () => {
            if (!isMounted) return;

            const wsBase = getWsBaseUrl();
            let wsUrl = '';

            try {
                // Request a short-lived (30s), single-use ticket to prevent token leakage in query strings/logs
                const ticketRes = await api.post('/websocket/ticket');
                const ticket = ticketRes?.data?.ticket;
                if (ticket) {
                    wsUrl = `${wsBase}/ws/alerts?ticket=${encodeURIComponent(ticket)}`;
                }
            } catch (err) {
                console.warn('WebSocket: Ticket request failed, skipping connect', err);
            }

            if (!wsUrl) {
                return;
            }


            try {
                ws = new WebSocket(wsUrl);

                ws.onopen = () => {
                    if (!isMounted) { ws.close(); return; }
                    console.log('[WS] Connected to alerts stream');
                };

                ws.onmessage = (event) => {
                    if (!isMounted) return;
                    try {
                        const data = JSON.parse(event.data);
                        const alertTypes = [
                            'low_stock_alert',
                            'fefo_expiry_alert',
                            'stock_critical_alert',
                            'cold_chain_warning',
                            'expiry.critical',
                            'stock.low',
                        ];
                        if (alertTypes.includes(data.type) || alertTypes.includes(data.event_topic) || data.event_topic) {
                            setAlerts(prev => [data, ...prev].slice(0, 15));
                        }
                        // Ignore pong frames silently
                    } catch (err) {
                        console.error('[WS] Failed to parse message', err);
                    }
                };

                ws.onclose = (event) => {
                    if (!isMounted) return;
                    // Code 4001 = authentication failure — do not reconnect
                    if (event.code === 4001) {
                        console.warn('[WS] Authentication rejected — not reconnecting:', event.reason);
                        return;
                    }
                    console.log('[WS] Disconnected, reconnecting in 3s...');
                    // Cancel any pending reconnect before scheduling a new one
                    if (reconnectTimeoutRef.current) clearTimeout(reconnectTimeoutRef.current);
                    reconnectTimeoutRef.current = setTimeout(connect, 3000);
                };

                ws.onerror = (err) => {
                    console.error('[WS] Connection error', err);
                };
            } catch (err) {
                console.error('[WS] Failed to instantiate WebSocket', err);
            }
        };

        connect();

        return () => {
            isMounted = false;
            if (reconnectTimeoutRef.current) {
                clearTimeout(reconnectTimeoutRef.current);
                reconnectTimeoutRef.current = null;
            }
            if (ws) {
                ws.onclose = null; // Prevent reconnect loop on intentional close
                ws.close();
            }
        };
    }, [user]);

    const clearAlert = (index) => {
        setAlerts(prev => prev.filter((_, i) => i !== index));
    };

    const clearAllAlerts = () => {
        setAlerts([]);
    };

    return (
        <WebSocketContext.Provider value={{ alerts, clearAlert, clearAllAlerts }}>
            {children}
        </WebSocketContext.Provider>
    );
}

export function useWebSocketAlerts() {
    const context = useContext(WebSocketContext);
    if (!context) {
        return { alerts: [], clearAlert: () => {}, clearAllAlerts: () => {} };
    }
    return context;
}