import { Link, useNavigate, useLocation, matchPath } from 'react-router-dom';
import { useState, useEffect } from 'react';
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

const Header = () => {
    const { user, logout } = useAuth();
    const navigate = useNavigate();
    const location = useLocation();

    // Состояние для названия жилья (для крошек)
    const [propertyName, setPropertyName] = useState('');

    const isHomePage = location.pathname === '/';
    const cabinetLink = user?.role === 'OWNER' ? '/owner/dashboard' : '/profile';

    // Ищем ID жилья в URL (для /properties/:id и /owner/properties/:id)
    const propertyMatch = matchPath('/properties/:id', location.pathname) || 
                          matchPath('/owner/properties/:id', location.pathname);
    const propertyId = propertyMatch?.params?.id;

    useEffect(() => {
        if (propertyId && propertyId !== 'new') {
            getPropertyById(propertyId)
                .then(data => setPropertyName(data.title))
                .catch(() => setPropertyName('Карточка житла'));
        } else if (propertyId === 'new') {
            setPropertyName('Створення гніздечка');
        } else {
            setPropertyName('');
        }
    }, [propertyId]);

    const handleLogout = () => {
        logout();
        navigate('/');
    };

    // Динамический рендер крошек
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

    return (
        <header className="header-wrapper">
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

            {/* Большой блок с поиском на главной */}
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
                                        <input type="text" placeholder="Країна, місто, адреса..." className="search-input" />
                                    </div>

                                    <div className="search-categories">
                                        <div className="category-btn">
                                            <span className="cat-icon"><Icon name="hotel" /></span>
                                            <span className="cat-text">Готелі</span>
                                        </div>
                                        <div className="category-btn">
                                            <span className="cat-icon"><Icon name="home" /></span>
                                            <span className="cat-text">Житло</span>
                                        </div>
                                        <div className="category-btn">
                                            <span className="cat-icon is-dark"><Icon name="clock" /></span>
                                            <span className="cat-text">Тривала оренда</span>
                                        </div>
                                    </div>
                                </div>

                                <div className="search-row-bottom">
                                    <div className="search-field">
                                        <span className="field-icon"><Icon name="checkIn" /></span>
                                        <div className="field-info">
                                            <span className="field-label">В'їзд</span>
                                            <span className="field-value">Обрати дату</span>
                                        </div>
                                    </div>
                                    <div className="search-field">
                                        <span className="field-icon"><Icon name="checkOut" /></span>
                                        <div className="field-info">
                                            <span className="field-label">Виїзд</span>
                                            <span className="field-value">Обрати дату</span>
                                        </div>
                                    </div>
                                    <div className="search-field">
                                        <span className="field-icon"><Icon name="people" /></span>
                                        <div className="field-info">
                                            <span className="field-label">Кількість</span>
                                            <span className="field-value">2 особи</span>
                                        </div>
                                    </div>
                                </div>
                            </div>
                            
                            <Link to="/search" className="main-search-btn" style={{ display: 'inline-block', textAlign: 'center', textDecoration: 'none', color: '#000' }}>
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