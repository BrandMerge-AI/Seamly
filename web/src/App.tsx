import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { NotificationsProvider } from './lib/notifications';
import { ProtectedAgentRoute } from './routes/ProtectedAgentRoute';
import { HomePage } from './pages/HomePage';
import { AgentPage } from './pages/AgentPage';
import { StudioPage } from './pages/StudioPage';
import { DiscoverBrandsPage } from './pages/DiscoverBrandsPage';
import { DiscoverCreatorsPage } from './pages/DiscoverCreatorsPage';
import { ProfilePage } from './pages/ProfilePage';
import { LoginPage } from './pages/LoginPage';
import { MessagesPage } from './pages/MessagesPage';

export function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <NotificationsProvider>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/home" element={<Navigate to="/" replace />} />
          <Route path="/studio" element={<StudioPage />} />
          <Route path="/descopera/branduri" element={<DiscoverBrandsPage />} />
          <Route path="/descopera/creatori" element={<DiscoverCreatorsPage />} />
          <Route path="/profil" element={<ProfilePage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/mesaje" element={<ProtectedAgentRoute><MessagesPage /></ProtectedAgentRoute>} />
          <Route path="/mesaje/:id" element={<ProtectedAgentRoute><MessagesPage /></ProtectedAgentRoute>} />
          <Route path="/agent" element={<ProtectedAgentRoute><AgentPage /></ProtectedAgentRoute>} />
          <Route path="/agent/:conversationId" element={<ProtectedAgentRoute><AgentPage /></ProtectedAgentRoute>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        </NotificationsProvider>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
