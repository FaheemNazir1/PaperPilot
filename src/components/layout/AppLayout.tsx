import React, { useState } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { Sidebar } from './Sidebar';
import { Header } from './Header';
import { cn } from '../../lib/utils';

export const AppLayout: React.FC = () => {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [isCollapsed, setIsCollapsed] = useState(false);
  const location = useLocation();
  const isFullHeightChat = location.pathname.startsWith('/assistant');

  return (
    <div
      className={cn(
        'bg-[#F5F6F8] text-[#202735] flex',
        isFullHeightChat ? 'h-screen overflow-hidden' : 'min-h-screen',
      )}
    >
      <Sidebar
        isOpen={mobileNavOpen}
        onCloseMobile={() => setMobileNavOpen(false)}
        isCollapsed={isCollapsed}
        onToggleCollapse={() => setIsCollapsed(!isCollapsed)}
      />

      <div
        className={cn(
          'flex-1 flex flex-col min-w-0 transition-all duration-200 ease-in-out',
          isFullHeightChat && 'h-full overflow-hidden',
          isCollapsed ? 'lg:pl-[4.25rem]' : 'lg:pl-64',
        )}
      >
        <Header
          onOpenMobileNav={() => setMobileNavOpen(true)}
          isSidebarCollapsed={isCollapsed}
          onToggleSidebarCollapse={() => setIsCollapsed(!isCollapsed)}
        />

        <main
          className={cn(
            'flex-1 w-full',
            isFullHeightChat
              ? 'min-h-0 flex flex-col overflow-hidden'
              : 'px-4 sm:px-6 lg:px-8 py-6 lg:py-7 max-w-7xl mx-auto',
          )}
        >
          <div
            key={location.pathname}
            className={cn(
              'pp-page-enter',
              isFullHeightChat && 'flex-1 min-h-0 flex flex-col overflow-hidden',
            )}
          >
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
};
