import { Link, useNavigate, useLocation, matchPath } from 'react-router-dom';
import { useState, useEffect, useRef } from 'react';
import { useAuth } from '../../hooks/useAuth';
import { getPropertyById } from '../../api/properties';
import Icon from '../common/Icon';
import LogoMark from '../common/LogoMark';

const Logo = () => (
    <div className="logo-container">
        <LogoMark size={36} />
        <span className="logo-text">RoamNest</span>
    </div>
);

const getTodayISO = () => {
    const d = new Date();
    const tzOffset = d.getTimezoneOffset() * 60000;
    return new Date(d.getTime() - tzOffset).toISOString().split('T')[0];
};

const formatDate = (iso) => {
    if (!iso) return 'Обрати дату';
    const [y, m, d] = iso.split('-');
    return `${d}.${m}.${y}`;
};

const formatGuests = (n) => {
    const num = Number(n);
    if (!num) return 'Будь-яка';
    const mod10 = num % 10;
    const mod100 = num % 100;
    if (mod10 === 1 && mod100 !== 11) return `${num} особа`;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return `${num} особи`;
    return `${num} осіб`;
};

const Header = () => {
    const { user, logout } = useAuth();
    const navigate = useNavigate();
    const location = useLocation();

    const today = getTodayISO();

    const checkInRef = useRef(null);
    const checkOutRef = useRef(null);
    const guestsRef = useRef(null);

    // По умолчанию НИЧЕГО не выбрано — показываем и отели, и жилье
    const [heroSearch, setHeroSearch] = useState({
        q: '',
        check_in: '',
        check_out: '',
        guests: '2',
        property_type: '', // '' | 'HOTEL' | 'HOUSING' | 'LONG_TERM'
    });

    const isHomePage = location.pathname === '/';
    const cabinetLink = user?.role === 'OWNER' ? '/owner/dashboard' : '/profile';

    const propertyMatch =
        matchPath('/properties/:id', location.pathname) ||
        matchPath('/owner/properties/:id', location.pathname);
    const propertyId = propertyMatch?.params?.id;

    // назва житла для «хлібних крихт»
    const [fetched, setFetched] = useState({ id: null, title: '' });
    useEffect(() => {
        if (!propertyId || propertyId === 'new') return undefined;
        let alive = true;
        getPropertyById(propertyId)
            .then((data) => alive && setFetched({ id: propertyId, title: data.title }))
            .catch(() => alive && setFetched({ id: propertyId, title: 'Карточка житла' }));
        return () => { alive = false; };
    }, [propertyId]);
    const propertyName = propertyId === 'new'
        ? 'Створення гніздечка'
        : fetched.id === propertyId ? fetched.title : '';

    const handleLogout = () => {
        logout();
        navigate('/');
    };

    const setHeroField = (key, value) => {
        setHeroSearch(prev => ({ ...prev, [key]: value }));
    };

    // Повторный клик снимает выбор
    const togglePropertyType = (value) => {
        setHeroSearch(prev => ({
            ...prev,
            property_type: prev.property_type === value ? '' : value,
        }));
    };

    const buildSearchUrl = () => {
        const params = new URLSearchParams();

        if (heroSearch.q.trim()) params.set('q', heroSearch.q.trim());

        const validDates =
            heroSearch.check_in &&
            heroSearch.check_out &&
            heroSearch.check_in < heroSearch.check_out &&
            heroSearch.check_in >= today;

        if (validDates) {
            params.set('check_in', heroSearch.check_in);
            params.set('check_out', heroSearch.check_out);
        }

        if (heroSearch.guests) params.set('guests', heroSearch.guests);
        if (heroSearch.property_type) params.set('property_type', heroSearch.property_type);

        const qs = params.toString();
        return `/search${qs ? `?${qs}` : ''}`;
    };

    const renderBreadcrumbs = () => {
        const path = location.pathname;

        if (path === '/') return <span className="current">Головна</span>;

        if (path === '/search') {
            return (
                <>
                    <Link to="/">Головна</Link>
                    <span className="separator">\</span>
                    <span className="current">Варіанти проживання</span>
                </>
            );
        }

        if (path.startsWith('/properties/')) {
            return (
                <>
                    <Link to="/">Головна</Link>
                    <span className="separator">\</span>
                    <Link to="/search">Варіанти проживання</Link>
                    <span className="separator">\</span>
                    <span className="current">{propertyName || 'Завантаження...'}</span>
                    <span className="separator">\</span>
                    <Link to="/profile">Кабінет</Link>
                </>
            );
        }

        if (path === '/profile' || path === '/checkout') {
            return (
                <>
                    <Link to="/">Головна</Link>
                    <span className="separator">\</span>
                    <span className="current">Кабінет</span>
                </>
            );
        }

        if (path.startsWith('/owner/')) {
            let subPage = '';
            if (path === '/owner/calendar') subPage = 'Календар';
            if (path === '/owner/analytics') subPage = 'Аналітика та фінанси';
            if (path.includes('/properties/')) subPage = 'Редагування';

            return (
                <>
                    <Link to="/">Головна</Link>
                    <span className="separator">\</span>
                    <Link to="/owner/dashboard">Кабінет</Link>
                    {subPage && (
                        <>
                            <span className="separator">\</span>
                            <span className="current">{subPage}</span>
                        </>
                    )}
                </>
            );
        }

        return <Link to="/">Головна</Link>;
    };

    const activeStyle = {
        boxShadow: '0 0 0 2px #f5b942',
        borderRadius: '12px',
    };

    const overlayControlStyle = {
        position: 'absolute',
        inset: 0,
        width: '100%',
        height: '100%',
        opacity: 0,
        cursor: 'pointer',
        zIndex: 2,
    };

    return (
        <header className="header-wrapper">
            {/* CSS-трюк: делаем иконку календаря на весь инпут, чтобы календарь открывался кликом в любом месте */}
            <style>{`
                .rn-date-overlay::-webkit-calendar-picker-indicator {
                    position: absolute;
                    inset: 0;
                    width: 100%;
                    height: 100%;
                    margin: 0;
                    padding: 0;
                    opacity: 0;
                    cursor: pointer;
                }
            `}</style>

            <div className="top-nav">
                <div className="container header-container">
                    <div className="nav-left">
                        <Link to="/" style={{ textDecoration: 'none' }}>
                            <Logo />
                        </Link>

                        <div className="breadcrumbs">
                            {renderBreadcrumbs()}
                        </div>
                    </div>

                    <nav className="nav-right">
                        <button className="nav-btn">Підтримка</button>
                        <button className="nav-btn">
                            USD <span className="arrow">▼</span> <div className="flag-icon"></div>
                        </button>

                        {user ? (
                            <>
                                <button onClick={handleLogout} className="nav-btn">Вийти</button>
                                <Link to={cabinetLink}>
                                    <div className="avatar-circle"></div>
                                </Link>
                            </>
                        ) : (
                            <>
                                <Link to="/register" className="nav-btn">Реєстрація</Link>
                                <div className="avatar-circle"></div>
                            </>
                        )}
                    </nav>
                </div>
            </div>

            {isHomePage && (
                <section className="hero-section">
                    <div className="hero-bg-image"></div>
                    <div className="hero-overlay"></div>

                    <div className="hero-content container">
                        <h1 className="hero-title">RoamNest</h1>
                        <h2 className="hero-subtitle">
                            Твоє затишне гніздечко<br />
                            у будь-якій подорожі
                        </h2>

                        <div className="search-container">
                            <div className="search-box">
                                <div className="search-row-top">
                                    <div className="search-input-wrapper">
                                        <span className="search-icon"><Icon name="search" /></span>
                                        <input
                                            type="text"
                                            placeholder="Країна, місто, адреса..."
                                            className="search-input"
                                            value={heroSearch.q}
                                            onChange={(e) => setHeroField('q', e.target.value)}
                                        />
                                    </div>

                                    <div className="search-categories">
                                        <div
                                            className={`category-btn ${heroSearch.property_type === 'HOTEL' ? 'is-active' : ''}`}
                                            style={heroSearch.property_type === 'HOTEL' ? activeStyle : undefined}
                                            onClick={() => togglePropertyType('HOTEL')}
                                        >
                                            <span className="cat-icon"><Icon name="hotel" /></span>
                                            <span className="cat-text">Готелі</span>
                                        </div>

                                        <div
                                            className={`category-btn ${heroSearch.property_type === 'HOUSING' ? 'is-active' : ''}`}
                                            style={heroSearch.property_type === 'HOUSING' ? activeStyle : undefined}
                                            onClick={() => togglePropertyType('HOUSING')}
                                        >
                                            <span className="cat-icon"><Icon name="home" /></span>
                                            <span className="cat-text">Житло</span>
                                        </div>

                                        <div
                                            className={`category-btn ${heroSearch.property_type === 'LONG_TERM' ? 'is-active' : ''}`}
                                            style={heroSearch.property_type === 'LONG_TERM' ? activeStyle : undefined}
                                            onClick={() => togglePropertyType('LONG_TERM')}
                                        >
                                            <span className="cat-icon is-dark"><Icon name="clock" /></span>
                                            <span className="cat-text"><span className="cat-long">Тривала оренда</span><span className="cat-short">1 міс.+</span></span>
                                        </div>
                                    </div>
                                </div>

                                <div className="search-row-bottom">
                                    {/* В'їзд */}
                                    <div
                                        className="search-field"
                                        style={{ position: 'relative', cursor: 'pointer' }}
                                    >
                                        <span className="field-icon"><Icon name="checkIn" /></span>
                                        <div className="field-info">
                                            <span className="field-label">В'їзд</span>
                                            <span className="field-value">{formatDate(heroSearch.check_in)}</span>
                                        </div>
                                        <input
                                            ref={checkInRef}
                                            type="date"
                                            className="rn-date-overlay"
                                            min={today}
                                            value={heroSearch.check_in}
                                            onClick={(e) => {
                                                try { e.currentTarget.showPicker?.(); } catch { /* браузер без showPicker */ }
                                            }}
                                            onChange={(e) => {
                                                const v = e.target.value;
                                                setHeroSearch(prev => ({
                                                    ...prev,
                                                    check_in: v,
                                                    check_out: prev.check_out && v >= prev.check_out ? '' : prev.check_out,
                                                }));
                                            }}
                                            style={overlayControlStyle}
                                        />
                                    </div>

                                    {/* Виїзд */}
                                    <div
                                        className="search-field"
                                        style={{ position: 'relative', cursor: 'pointer' }}
                                    >
                                        <span className="field-icon"><Icon name="checkOut" /></span>
                                        <div className="field-info">
                                            <span className="field-label">Виїзд</span>
                                            <span className="field-value">{formatDate(heroSearch.check_out)}</span>
                                        </div>
                                        <input
                                            ref={checkOutRef}
                                            type="date"
                                            className="rn-date-overlay"
                                            min={heroSearch.check_in || today}
                                            value={heroSearch.check_out}
                                            onClick={(e) => {
                                                try { e.currentTarget.showPicker?.(); } catch { /* браузер без showPicker */ }
                                            }}
                                            onChange={(e) => setHeroField('check_out', e.target.value)}
                                            style={overlayControlStyle}
                                        />
                                    </div>

                                    {/* Кількість */}
                                    <div
                                        className="search-field"
                                        style={{ position: 'relative', cursor: 'pointer' }}
                                    >
                                        <span className="field-icon"><Icon name="people" /></span>
                                        <div className="field-info">
                                            <span className="field-label">Кількість</span>
                                            <span className="field-value">{formatGuests(heroSearch.guests)}</span>
                                        </div>
                                        <select
                                            ref={guestsRef}
                                            value={heroSearch.guests}
                                            onChange={(e) => setHeroField('guests', e.target.value)}
                                            style={overlayControlStyle}
                                        >
                                            <option value="">Будь-яка</option>
                                            {Array.from({ length: 16 }, (_, i) => i + 1).map((n) => (
                                                <option key={n} value={String(n)}>{formatGuests(n)}</option>
                                            ))}
                                        </select>
                                    </div>
                                </div>
                            </div>

                            <Link
                                to={buildSearchUrl()}
                                className="main-search-btn"
                                style={{ display: 'inline-block', textAlign: 'center', textDecoration: 'none', color: '#000' }}
                            >
                                Пошук
                            </Link>
                        </div>
                    </div>
                </section>
            )}
        </header>
    );
};

export default Header;