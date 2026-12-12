import React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

export const ProtectedAgentRoute: React.FC<{ children: React.ReactElement }> = ({ children }) => {
  const { session, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="min-h-screen bg-[#0A0A0F] flex items-center justify-center">
        <div
          className="h-8 w-8 rounded-full border-2 border-[#e7239c] border-t-[#23e76e] animate-spin"
          aria-label="Se încarcă sesiunea"
        />
      </div>
    );
  }

  if (!session?.user) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return children;
};
