import React from 'react';
import { Navigate, useLocation, Outlet } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { Feather, Loader2 } from 'lucide-react';

interface ProtectedRouteProps {
  children?: React.ReactNode;
}

export const ProtectedRoute: React.FC<ProtectedRouteProps> = ({ children }) => {
  const { currentUser, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="min-h-screen w-full bg-[#F5F6F8] flex flex-col items-center justify-center text-[#202735]">
        <div className="flex flex-col items-center gap-4 p-8 rounded-xl bg-white border border-[#E3E7ED] shadow-elevated">
          <div className="relative">
            <div className="w-12 h-12 rounded-lg bg-[#202735] flex items-center justify-center text-[#B6D894]">
              <Feather className="w-5 h-5" />
            </div>
            <div className="absolute -bottom-1 -right-1 bg-white rounded-full p-0.5 border border-[#E3E7ED]">
              <Loader2 className="w-3.5 h-3.5 text-[#35415A] animate-spin" />
            </div>
          </div>
          <div className="text-center">
            <div className="text-sm font-semibold text-[#202735]">PaperPilot Workspace</div>
            <div className="text-xs text-[#737D8C] mt-1">Verifying research session…</div>
          </div>
        </div>
      </div>
    );
  }

  if (!currentUser) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return children ? <>{children}</> : <Outlet />;
};
