import { NavLink, useLocation } from 'react-router-dom';
import { useAuth } from '../../hooks/useAuth';
import Icon from '../common/Icon';
import LogoMark from '../common/LogoMark';
import './MobileNav.css';

// Нижня панель для телефона: завжди закріплена внизу екрана (видно лише до 768px)
const MobileNav = () => {
    const { user } = useAuth();
    const { pathname } = useLocation();
    const isOwner = user?.role === 'OWNER';
    const cabinet = !user ? '/register' : isOwner ? '/owner/dashboard' : '/profile';
    const trips = !user ? '/register' : isOwner ? '/owner/bookings' : '/trips';

    const items = [
        { to: cabinet, label: 'Діалоги', icon: 'navChat', active: false },
        { to: trips, label: 'Поїздки', icon: 'navTrips', active: ['/owner/bookings', '/trips', '/checkout'].includes(pathname) },
        { to: '/', label: 'RoamNest', logo: true, active: pathname === '/' },
        { to: '/search', label: 'Пошук', icon: 'navSearch', active: pathname === '/search' || pathname.startsWith('/properties/') },
        {
            to: cabinet, label: 'Профіль', icon: 'navProfile',
            active: ['/profile', '/owner/dashboard', '/register', '/my-reviews'].includes(pathname)
                || (pathname.startsWith('/owner/') && pathname !== '/owner/bookings'),
        },
    ];

    return (
        <nav className="rn-mnav" aria-label="Мобільне меню">
            {items.map((it) => (
                <NavLink
                    key={it.label}
                    to={it.to}
                    className={`rn-mnav__item ${it.logo ? 'rn-mnav__item--logo' : ''} ${it.active ? 'is-active' : ''}`}
                    aria-current={it.active ? 'page' : undefined}
                    end
                >
                    {it.logo ? <LogoMark size={30} color={it.active ? '#FFF6EC' : '#FCC05F'} /> : <Icon name={it.icon} size="26" />}
                    <span>{it.label}</span>
                </NavLink>
            ))}
        </nav>
    );
};

export default MobileNav;