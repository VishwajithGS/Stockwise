import { Route, Routes } from 'react-router'

import Layout from './components/Layout'
import ProtectedRoute from './components/ProtectedRoute'
import { NAV_ITEMS } from './lib/nav'
import { MANAGERS, OWNER_ONLY } from './lib/roles'
import AlertsPage from './pages/AlertsPage'
import AnalyticsPage from './pages/AnalyticsPage'
import BacktestingPage from './pages/BacktestingPage'
import DashboardPage from './pages/DashboardPage'
import ForecastsPage from './pages/ForecastsPage'
import LoginPage from './pages/LoginPage'
import ModelPerformancePage from './pages/ModelPerformancePage'
import NotFoundPage from './pages/NotFoundPage'
import OnboardingPage from './pages/OnboardingPage'
import PlaceholderPage from './pages/PlaceholderPage'
import ProductDetailPage from './pages/ProductDetailPage'
import ProductFormPage from './pages/ProductFormPage'
import ProductsPage from './pages/ProductsPage'
import PurchaseOrderDetailPage from './pages/PurchaseOrderDetailPage'
import PurchaseOrderFormPage from './pages/PurchaseOrderFormPage'
import PurchaseOrdersPage from './pages/PurchaseOrdersPage'
import RecommendationsPage from './pages/RecommendationsPage'
import SalesImportPage from './pages/SalesImportPage'
import SalesPage from './pages/SalesPage'
import SettingsPage from './pages/SettingsPage'
import SetupOwnerPage from './pages/SetupOwnerPage'
import SuppliersPage from './pages/SuppliersPage'
import UsersPage from './pages/UsersPage'
import WhatIfPage from './pages/WhatIfPage'

const placeholders = NAV_ITEMS.filter((item) => !item.built)

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/setup" element={<SetupOwnerPage />} />

      <Route element={<ProtectedRoute />}>
        <Route element={<Layout />}>
          <Route index element={<DashboardPage />} />
          <Route path="products" element={<ProductsPage />} />
          <Route path="products/:id" element={<ProductDetailPage />} />
          <Route path="sales" element={<SalesPage />} />
          <Route path="alerts" element={<AlertsPage />} />

          <Route element={<ProtectedRoute roles={MANAGERS} />}>
            <Route path="products/new" element={<ProductFormPage />} />
            <Route path="products/:id/edit" element={<ProductFormPage />} />
            <Route path="suppliers" element={<SuppliersPage />} />
            <Route path="sales/import" element={<SalesImportPage />} />
            <Route path="purchase-orders" element={<PurchaseOrdersPage />} />
            <Route path="purchase-orders/new" element={<PurchaseOrderFormPage />} />
            <Route path="purchase-orders/:id" element={<PurchaseOrderDetailPage />} />
            <Route path="purchase-orders/:id/edit" element={<PurchaseOrderFormPage />} />
            <Route path="analytics/:tab?" element={<AnalyticsPage />} />
            <Route path="forecasts" element={<ForecastsPage />} />
            <Route path="model-performance" element={<ModelPerformancePage />} />
            <Route path="recommendations/:tab?" element={<RecommendationsPage />} />
            <Route path="what-if" element={<WhatIfPage />} />
            <Route path="backtesting/:runId?" element={<BacktestingPage />} />
            <Route path="onboarding/:step?" element={<OnboardingPage />} />
          </Route>

          <Route element={<ProtectedRoute roles={OWNER_ONLY} />}>
            <Route path="users" element={<UsersPage />} />
            <Route path="settings" element={<SettingsPage />} />
          </Route>

          {placeholders.map((item) => (
            <Route
              key={item.to}
              path={item.to.slice(1)}
              element={
                <ProtectedRoute roles={item.roles}>
                  <PlaceholderPage title={item.label} blurb={item.blurb} />
                </ProtectedRoute>
              }
            />
          ))}

          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  )
}
