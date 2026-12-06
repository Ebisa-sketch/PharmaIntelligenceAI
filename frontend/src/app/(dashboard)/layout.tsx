'use client';

import React, { useState, useRef, useEffect } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useAuth } from '@/context/AuthContext';
import {
  LayoutDashboard,
  Package,
  Layers,
  CalendarClock,
  History,
  TrendingUp,
  AlertTriangle,
  Clock,
  RefreshCw,
  CheckCircle2,
  Building2,
  FileBarChart2,
  LogOut,
  ChevronRight,
  ChevronLeft,
  Activity,
  Menu,
  X,
  Cpu,
  Users,
  ShieldCheck,
  Settings as SettingsIcon,
  Bell,
  UploadCloud,
} from 'lucide-react';
import { notificationsApi } from '@/lib/api';
import { NotificationItem } from '@/types';

interface NavItem {
  name: string;
  href: string;
  icon: React.ElementType;
  roles?: string[];
}

const navSections: { title: string; items: NavItem[] }[] = [
  {
    title: 'Operations & Stock',
    items: [
      { name: 'Executive Overview', href: '/dashboard', icon: LayoutDashboard },
      { name: 'Medicine Inventory', href: '/inventory', icon: Package },
      { name: 'NEML Medicines', href: '/inventory/medicines', icon: Layers },
      { name: 'Batch Lot Tracking', href: '/inventory/batches', icon: CalendarClock },
      { name: 'Bin-Card Transactions', href: '/inventory/transactions', icon: History },
      { name: 'Data & Ledger Import', href: '/inventory/import', icon: UploadCloud },
    ],
  },
  {
    title: 'AI Decision Engines',
    items: [
      { name: 'Demand Forecasting', href: '/forecasting', icon: TrendingUp },
      { name: 'Stockout Intelligence', href: '/stockout-intelligence', icon: AlertTriangle },
      { name: 'Expiry Prevention', href: '/expiry-prevention', icon: Clock },
      { name: 'Redistribution Optimizer', href: '/redistribution', icon: RefreshCw },
      { name: 'AI Model Laboratory', href: '/ai-laboratory', icon: Cpu },
    ],
  },
  {
    title: 'Governance & Analytics',
    items: [
      { name: 'Data Quality (DQI)', href: '/data-quality', icon: CheckCircle2 },
      { name: 'Reports & Analytics', href: '/reports', icon: FileBarChart2 },
      { name: 'Audit & Compliance', href: '/audit-logs', icon: ShieldCheck },
    ],
  },
  {
    title: 'Administration',
    items: [
      { name: 'Facilities Directory', href: '/facilities', icon: Building2 },
      { name: 'User Management', href: '/users', icon: Users, roles: ['admin'] },
      { name: 'System Settings', href: '/settings', icon: SettingsIcon },
    ],
  },
];

const QUICK_ALERTS = [
  {
    id: 1,
    title: 'Critical Stockout: Amoxicillin 500mg',
    facility: 'Jimma University Medical Center',
    severity: 'critical',
    time: '12m ago',
    href: '/stockout-intelligence',
  },
  {
    id: 2,
    title: 'Impending Expiry: Artemether-Lumefantrine',
    facility: 'Tikur Anbessa Specialized Hospital',
    severity: 'high',
    time: '45m ago',
    href: '/expiry-prevention',
  },
  {
    id: 3,
    title: 'MILP Transfer Route Formulated',
    facility: "St. Paul's MMC -> Hawassa Referral",
    severity: 'info',
    time: '2h ago',
    href: '/redistribution',
  },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, logout } = useAuth();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [desktopCollapsed, setDesktopCollapsed] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [liveAlerts, setLiveAlerts] = useState<NotificationItem[]>([]);
  const [notificationsLoaded, setNotificationsLoaded] = useState(false);
  const notifRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    async function loadAlerts() {
      try {
        const notifs = await notificationsApi.list(undefined, 8);
        setLiveAlerts(notifs || []);
        setNotificationsLoaded(true);
      } catch (err) {
        console.error('Failed to load notifications in layout:', err);
      }
    }
    loadAlerts();
  }, []);

  const handleAlertClick = async (alert: any) => {
    setNotificationsOpen(false);
    if (alert?.id && !alert.isRead && notificationsLoaded) {
      setLiveAlerts((prev) =>
        prev.map((item) => (item.id === alert.id ? { ...item, isRead: true } : item))
      );
      await notificationsApi.markRead(alert.id);
    }
  };

  const handleMarkAllHeaderRead = async () => {
    setLiveAlerts((prev) => prev.map((item) => ({ ...item, isRead: true })));
    await notificationsApi.markAllRead();
  };

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (notifRef.current && !notifRef.current.contains(event.target as Node)) {
        setNotificationsOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const isActive = (href: string) => {
    if (href === '/dashboard' || href === '/inventory') return pathname === href;
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  const canViewItem = (item: NavItem) => {
    if (!item.roles || item.roles.length === 0) return true;
    const role = (user?.role || '').toLowerCase();
    if (!role) return false;
    if (item.roles.includes(role)) return true;
    if (item.roles.includes('admin') && role === 'system_admin') return true;
    return false;
  };

  const unreadCount = liveAlerts.filter((a) => !a.isRead).length;
  const currentSectionTitle =
    pathname.split('/')[1]?.replace(/-/g, ' ') || 'Executive Overview';

  return (
    <div className="h-screen w-screen overflow-hidden flex bg-slate-50 text-slate-900 font-sans">
      {/* Mobile Backdrop */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-40 bg-slate-950/60 backdrop-blur-xs lg:hidden"
          onClick={() => setMobileMenuOpen(false)}
        />
      )}

      {/* Executive Clinical Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 h-screen bg-[#081020] text-slate-100 flex flex-col border-r border-slate-800/80 transition-all duration-200 lg:translate-x-0 ${
          mobileMenuOpen ? 'translate-x-0' : '-translate-x-full'
        } lg:static lg:h-screen lg:shrink-0 ${desktopCollapsed ? 'lg:w-[76px]' : 'lg:w-[264px]'} w-[264px]`}
      >
        {/* Brand Header */}
        <div className="h-16 flex items-center justify-between px-4 border-b border-slate-800/80 bg-[#050b18]">
          <Link
            href="/dashboard"
            className={`flex items-center gap-3 overflow-hidden ${
              desktopCollapsed ? 'mx-auto' : ''
            }`}
          >
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-blue-600 via-sky-600 to-emerald-600 flex items-center justify-center text-white shadow-md shadow-blue-900/40 shrink-0">
              <Activity className="w-4 h-4" strokeWidth={2.4} />
            </div>
            {!desktopCollapsed && (
              <div className="min-w-0">
                <span className="font-bold text-[15px] tracking-tight text-white block truncate leading-tight">
                  PharmaIntelligence
                </span>
                <span className="text-[10px] block text-slate-400 font-semibold tracking-[0.08em] uppercase truncate mt-0.5">
                  Ethiopian Health DSS
                </span>
              </div>
            )}
          </Link>
          <button
            onClick={() => setMobileMenuOpen(false)}
            className="text-slate-400 hover:text-white lg:hidden p-1 rounded-md hover:bg-slate-800"
            aria-label="Close Sidebar"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Navigation Links */}
        <nav className="flex-1 px-3 py-5 space-y-6 overflow-y-auto">
          {navSections.map((section) => {
            const visibleItems = section.items.filter(canViewItem);
            if (visibleItems.length === 0) return null;
            return (
              <div key={section.title} className="space-y-1">
                {!desktopCollapsed && (
                  <div className="px-3 text-[10px] font-bold text-slate-400/90 uppercase tracking-[0.09em] mb-2 truncate">
                    {section.title}
                  </div>
                )}
                {visibleItems.map((item) => {
                  const active = isActive(item.href);
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.href}
                      href={item.href as any}
                      onClick={() => setMobileMenuOpen(false)}
                      title={desktopCollapsed ? item.name : undefined}
                      className={`group relative flex items-center ${
                        desktopCollapsed ? 'justify-center px-2' : 'px-3'
                      } py-2.5 text-[13px] font-medium rounded-lg transition-all ${
                        active
                          ? 'bg-blue-600/20 text-white font-semibold border border-blue-500/30 shadow-xs'
                          : 'text-slate-300 border border-transparent hover:bg-slate-800/70 hover:text-white'
                      }`}
                    >
                      {active && !desktopCollapsed && (
                        <span
                          aria-hidden="true"
                          className="absolute left-0 top-1.5 bottom-1.5 w-1 rounded-r-full bg-blue-400"
                        />
                      )}
                      <div className="flex items-center gap-3 min-w-0">
                        <Icon
                          className={`w-4 h-4 shrink-0 transition-colors ${
                            active
                              ? 'text-blue-400'
                              : 'text-slate-400 group-hover:text-slate-200'
                          }`}
                        />
                        {!desktopCollapsed && <span className="truncate">{item.name}</span>}
                      </div>
                    </Link>
                  );
                })}
              </div>
            );
          })}
        </nav>

        {/* Desktop Collapse Control */}
        <div className="hidden lg:flex items-center justify-between px-3 py-2.5 border-t border-slate-800/80 bg-[#060d1b]">
          {!desktopCollapsed && (
            <span className="text-[11px] font-mono text-slate-500 px-1">v1.0 • DSS</span>
          )}
          <button
            onClick={() => setDesktopCollapsed(!desktopCollapsed)}
            className={`p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/80 transition ${
              desktopCollapsed ? 'mx-auto' : ''
            }`}
            title={desktopCollapsed ? 'Expand Sidebar' : 'Collapse Sidebar'}
          >
            {desktopCollapsed ? (
              <ChevronRight className="w-4 h-4" />
            ) : (
              <div className="flex items-center gap-1 text-[11px] font-medium text-slate-400">
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Collapse</span>
              </div>
            )}
          </button>
        </div>

        {/* User Footer Card */}
        <div className="p-3 border-t border-slate-800/80 bg-[#050b18]">
          <div
            className={`flex ${
              desktopCollapsed ? 'flex-col gap-2 items-center py-2' : 'items-center justify-between p-2.5'
            } rounded-xl bg-slate-900/90 border border-slate-800`}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center font-bold text-xs shrink-0">
                {user?.full_name?.charAt(0) || 'U'}
              </div>
              {!desktopCollapsed && (
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-white truncate">
                    {user?.full_name || 'System User'}
                  </div>
                  <div className="text-[11px] text-slate-400 font-medium capitalize truncate">
                    {user?.role?.replace(/_/g, ' ') || 'Healthcare Staff'}
                  </div>
                </div>
              )}
            </div>
            <button
              onClick={() => logout()}
              title="Logout"
              aria-label="Logout"
              className="p-1.5 text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 rounded-lg transition-colors shrink-0"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col h-screen min-w-0 overflow-hidden">
        {/* Clean Executive Top Header */}
        <header className="h-16 shrink-0 bg-white border-b border-slate-200/90 px-4 sm:px-6 flex items-center justify-between z-30">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileMenuOpen(true)}
              className="p-2 -ml-2 text-slate-600 hover:text-slate-900 lg:hidden rounded-lg hover:bg-slate-100"
              aria-label="Open Sidebar"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="flex items-center gap-2 text-xs text-slate-500 min-w-0">
              <span className="font-semibold text-slate-800 hidden sm:inline">Operational Console</span>
              <ChevronRight className="w-3.5 h-3.5 text-slate-400 hidden sm:inline" />
              <span className="text-slate-900 capitalize font-semibold truncate text-sm sm:text-xs">
                {currentSectionTitle}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* Concise System Status */}
            <div className="hidden md:flex items-center gap-2 px-3 py-1.5 rounded-full bg-slate-50 border border-slate-200 text-xs font-medium text-slate-700">
              <span className="w-2 h-2 rounded-full bg-emerald-500" />
              <span>Decision Support Ready</span>
            </div>

            {/* Notifications Dropdown */}
            <div className="relative" ref={notifRef}>
              <button
                onClick={() => setNotificationsOpen(!notificationsOpen)}
                className={`p-2 rounded-lg border transition-colors relative ${
                  notificationsOpen
                    ? 'bg-slate-100 border-slate-300 text-slate-900'
                    : 'bg-white border-slate-200 text-slate-600 hover:text-slate-900 hover:bg-slate-50'
                }`}
                title="Notifications"
                aria-expanded={notificationsOpen}
              >
                <Bell className="w-4 h-4" />
                {unreadCount > 0 && (
                  <span className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-rose-600 text-white text-[10px] font-bold flex items-center justify-center">
                    {unreadCount}
                  </span>
                )}
              </button>

              {notificationsOpen && (
                <div className="absolute right-0 mt-2 w-80 sm:w-96 bg-white rounded-xl shadow-xl border border-slate-200 py-3 z-50 text-xs">
                  <div className="flex items-center justify-between px-4 pb-2.5 border-b border-slate-100">
                    <span className="font-semibold text-slate-900">Priority Alerts</span>
                    <div className="flex items-center gap-2">
                      {unreadCount > 0 && (
                        <button
                          type="button"
                          onClick={handleMarkAllHeaderRead}
                          className="text-[11px] text-blue-600 hover:text-blue-700 font-semibold"
                        >
                          Mark all read
                        </button>
                      )}
                      <span className="text-[10px] bg-slate-100 text-slate-700 font-bold px-2 py-0.5 rounded-full">
                        {unreadCount} Unread
                      </span>
                    </div>
                  </div>

                  <div className="divide-y divide-slate-100 max-h-72 overflow-y-auto">
                    {(notificationsLoaded ? liveAlerts : QUICK_ALERTS).length === 0 ? (
                      <div className="px-4 py-6 text-center text-slate-500">
                        All alerts reviewed. Zero active anomalies.
                      </div>
                    ) : (
                      (notificationsLoaded ? liveAlerts : QUICK_ALERTS).map((alert: any) => (
                        <Link
                          key={alert.id}
                          href={(alert.actionUrl || alert.href || '/notifications') as any}
                          onClick={() => handleAlertClick(alert)}
                          className={`block px-4 py-2.5 hover:bg-slate-50 transition ${
                            alert.isRead ? 'opacity-65' : ''
                          }`}
                        >
                          <div className="flex items-center justify-between">
                            <span
                              className={`px-1.5 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider ${
                                alert.severity === 'critical'
                                  ? 'bg-rose-100 text-rose-800'
                                  : alert.severity === 'high'
                                  ? 'bg-amber-100 text-amber-800'
                                  : 'bg-blue-100 text-blue-800'
                              }`}
                            >
                              {alert.severity}
                            </span>
                            <span className="text-[11px] text-slate-400">
                              {alert.timestamp
                                ? new Date(alert.timestamp).toLocaleTimeString([], {
                                    hour: '2-digit',
                                    minute: '2-digit',
                                  })
                                : alert.time || 'Recent'}
                            </span>
                          </div>
                          <div className="font-semibold text-slate-900 mt-1 truncate">
                            {alert.title}
                          </div>
                          <div className="text-[11px] text-slate-500 mt-0.5 truncate">
                            {alert.facility}
                          </div>
                        </Link>
                      ))
                    )}
                  </div>

                  <div className="px-4 pt-2.5 border-t border-slate-100 flex items-center justify-between text-[11px]">
                    <span className="text-slate-400">Clinical Alert Stream</span>
                    <Link
                      href="/notifications"
                      onClick={() => setNotificationsOpen(false)}
                      className="text-blue-600 hover:text-blue-700 font-semibold flex items-center gap-1"
                    >
                      View all alerts <ChevronRight className="w-3 h-3" />
                    </Link>
                  </div>
                </div>
              )}
            </div>

            {/* Current Facility Indicator */}
            <div className="text-right hidden xl:block border-l border-slate-200 pl-3">
              <div className="text-xs font-semibold text-slate-900 truncate max-w-[210px]">
                {user?.facility_name || 'Tikur Anbessa Specialized Hospital'}
              </div>
              <div className="text-[11px] font-mono text-slate-500">
                {user?.facility_id ? `ETH-FAC-${user.facility_id}` : 'ETH-ADD-TASH'}
              </div>
            </div>
          </div>
        </header>

        {/* Main Body */}
        <main className="flex-1 p-4 sm:p-6 md:p-8 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}
