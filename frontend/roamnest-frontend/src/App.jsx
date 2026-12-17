import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { FavoritesProvider } from './context/FavoritesContext';
import ProtectedRoute from './components/common/ProtectedRoute';
import Layout from './components/layout/Layout';

import Home from './pages/Home';
import Search from './pages/Search'; 
import Register from './pages/Register'; 
import PropertyDetails from './pages/PropertyDetails';
import BookingCheckout from './pages/BookingCheckout';
import Profile from './pages/Profile';
import MyReviews from './pages/MyReviews';

// Импорты для владельца
import OwnerDashboard from './pages/owner/OwnerDashboard';
import OwnerBookings from './pages/owner/OwnerBookings';
import OwnerPropertyForm from './pages/owner/OwnerPropertyForm';
import OwnerPropertyView from './pages/owner/OwnerPropertyView';
import OwnerCalendar from './pages/owner/OwnerCalendar';
import OwnerAnalytics from './pages/owner/OwnerAnalytics';

// Импорты для админа
import AdminUsers from './pages/admin/AdminUsers';
import AdminProperties from './pages/admin/AdminProperties';

function App() {
    return (
        <AuthProvider>
            <FavoritesProvider>
                <BrowserRouter>
                    <Routes>
                        {/* Публичные маршруты */}
                        <Route element={<Layout />}>
                            <Route path="/" element={<Home />} />
                            <Route path="/search" element={<Search />} />
                            <Route path="/properties/:id" element={<PropertyDetails />} />
                            <Route path="/register" element={<Register />} />
                        </Route>

                        {/* Защищенные маршруты (USER, OWNER, ADMIN) */}
                        <Route element={<ProtectedRoute allowedRoles={['USER', 'OWNER', 'ADMIN']} />}>
                            <Route element={<Layout />}>
                                <Route path="/profile" element={<Profile />} />
                                <Route path="/trips" element={<Profile view="trips" />} />
                                <Route path="/my-reviews" element={<MyReviews />} />
                                <Route path="/checkout" element={<BookingCheckout />} />
                            </Route>
                        </Route>

                        {/* Маршруты только для OWNER */}
                        <Route element={<ProtectedRoute allowedRoles={['OWNER']} />}>
                            <Route element={<Layout />}>
                                <Route path="/owner/dashboard" element={<OwnerDashboard />} />
                                <Route path="/owner/bookings" element={<OwnerBookings />} />
                                <Route path="/owner/calendar" element={<OwnerCalendar />} />
                                <Route path="/owner/analytics" element={<OwnerAnalytics />} />

                                {/* ВАЖНО: маршрут "new" должен идти ПЕРЕД маршрутом ":id" */}
                                <Route path="/owner/properties/new" element={<OwnerPropertyForm />} />
                                <Route path="/owner/properties/:id" element={<OwnerPropertyView />} />
                                <Route path="/owner/properties/:id/edit" element={<OwnerPropertyForm />} />
                            </Route>
                        </Route>

                        {/* Маршруты только для ADMIN */}
                        <Route element={<ProtectedRoute allowedRoles={['ADMIN']} />}>
                            <Route element={<Layout />}>
                                <Route path="/admin/users" element={<AdminUsers />} />
                                <Route path="/admin/properties" element={<AdminProperties />} />
                            </Route>
                        </Route>

                        {/* Редирект для несуществующих путей */}
                        <Route path="*" element={<Navigate to="/" replace />} />
                    </Routes>
                </BrowserRouter>
            </FavoritesProvider>
        </AuthProvider>
    );
}

export default App;