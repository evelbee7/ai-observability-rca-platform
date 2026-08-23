import { Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import ChatPage from './pages/ChatPage';
import IncidentDetailPage from './pages/IncidentDetailPage';
import IncidentsPage from './pages/IncidentsPage';
import ServiceMapPage from './pages/ServiceMapPage';
import ServicePage from './pages/ServicePage';

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<IncidentsPage />} />
        <Route path="/incidents/:id" element={<IncidentDetailPage />} />
        <Route path="/map" element={<ServiceMapPage />} />
        <Route path="/services/:service" element={<ServicePage />} />
        <Route path="/chat" element={<ChatPage />} />
        <Route path="*" element={<IncidentsPage />} />
      </Routes>
    </Layout>
  );
}
