import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getMyBookings, cancelBooking } from '../api/bookings';
import { getPropertyById } from '../api/properties';
import { useFavorites } from '../hooks/useFavorites';
import CabinetLayout from '../components/cabinet/CabinetLayout';
import CabinetSidebar from '../components/cabinet/CabinetSidebar';
import CabinetSection from '../components/cabinet/CabinetSection';
import ChatPreview from '../components/cabinet/ChatPreview';
import PropertyListItem from '../components/property/PropertyListItem';
import useCabinetData, { asList, mainImage } from '../components/cabinet/useCabinetData';
import Icon from '../components/common/Icon';
import useIsMobile from '../hooks/useIsMobile';
import placeholder from '../assets/property-placeholder.jpg';
import logoMark from '../assets/logo-watermark.png';
import { MyReviewsList } from './MyReviews';
import './MyReviews.css';

const ACTIVE = ['PENDING', 'CONFIRMED'];
const STATUS = {
    PENDING: 'Очікує підтвердження',
    CONFIRMED: 'Підтверджено',
    CANCELLED: 'Скасовано',
    REJECTED: 'Відхилено',
    COMPLETED: 'Завершено',
    NO_SHOW: 'Не зʼявився',
};

// вкладки кабінету на телефоні
const TABS = [
    { id: 'booked', label: 'Заброньоване житло', icon: 'tabBooked' },
    { id: 'history', label: 'Історія', icon: 'tabHistory' },
    { id: 'wish', label: 'Список бажань', icon: 'tabHeart' },
];

const shortDate = (s) => (s ? s.split('-').reverse().slice(0, 2).join('.') : '');

// Кабінет гостя
// view: 'profile' - кабінет; 'trips' - «Поїздки» (на телефоні - лише вкладки)
const Profile = ({ view = 'profile' }) => {
    const { user, profile, setProfile, card, loading, handleLogout } = useCabinetData();
    const [bookings, setBookings] = useState([]);
    const [places, setPlaces] = useState({});
    const { favorites } = useFavorites(); // спільний список обраного (FavoritesContext)

    const [reload, setReload] = useState(0);
    const [tab, setTab] = useState('booked'); // вкладка на телефоні
    const isMobile = useIsMobile();

    useEffect(() => {
        if (!user) return;
        const load = async () => {
            const list = asList(await getMyBookings().catch(() => []));
            setBookings(list);

            // фото й місто житла для кожного бронювання
            const ids = [...new Set(list.map((b) => b.property_id).filter(Boolean))];
            const loaded = await Promise.all(ids.map((id) => getPropertyById(id).catch(() => null)));
            setPlaces(Object.fromEntries(loaded.filter(Boolean).map((p) => [p.id, p])));
        };
        load();
    }, [user, reload]);

    const handleCancel = async (id) => {
        if (!window.confirm('Скасувати це бронювання?')) return;
        try {
            await cancelBooking(id);
            setReload((r) => r + 1);
        } catch (err) {
            const data = err.response?.data;
            alert(
                data?.detail ||
                (typeof data === 'string' ? data : null) ||
                'Не вдалося скасувати бронювання.'
            );
        }
    };

    if (loading) return <div className="loader">Завантаження...</div>;
    if (!profile) return <div className="loader">Немає доступу до даних...</div>;

    const active = bookings.filter((b) => ACTIVE.includes(b.status));
    const history = bookings.filter((b) => !ACTIVE.includes(b.status));

    const bookingRow = (b, isHistory) => {
        const place = places[b.property_id];
        return (
            <article className="rn-cab-item" key={b.id}>
                <img className="rn-cab-item__img" src={mainImage(place) || placeholder} alt="" />
                <div className="rn-cab-item__body">
                    <Link to={`/properties/${b.property_id}`} className="rn-cab-item__title">{b.property_title || place?.title}</Link>
                    <p className="rn-cab-item__meta">{[place?.city, place?.country].filter(Boolean).join(', ')}</p>
                    <p className="rn-cab-item__meta">{b.rental_unit_title}</p>
                    <span className="rn-cab-item__price">${Math.round(b.total_price || 0)}</span>

                    {!isHistory && (
                        <p className="rn-cab-item__meta" style={{ marginTop: '4px' }}>
                            Статус: <strong>{STATUS[b.status] || b.status}</strong>
                            {b.status === 'PENDING' && b.is_expired && (
                                <span style={{ color: '#b45309' }}> (термін минув)</span>
                            )}
                        </p>
                    )}

                    <div className="rn-cab-item__bottom">
                        {isHistory ? (
                            b.status === 'COMPLETED'
                                ? <Link to={`/properties/${b.property_id}`} className="rn-cab-item__action">Залишити відгук</Link>
                                : <span className="rn-cab-status">{STATUS[b.status] || b.status}</span>
                        ) : (
                            <button type="button" className="rn-cab-item__action rn-cab-item__action--outline" onClick={() => handleCancel(b.id)}>
                                Відмінити бронювання
                            </button>
                        )}
                        <span className={`rn-cab-dates ${isHistory ? 'rn-cab-dates--past' : ''}`}>
                            <span>{shortDate(b.check_in)}</span><i /><span>{shortDate(b.check_out)}</span>
                        </span>
                    </div>
                </div>
            </article>
        );
    };

    return (
        <CabinetLayout
            sidebar={isMobile && view === 'trips' ? null : (
                <CabinetSidebar profile={profile} card={card} onProfileSaved={setProfile} onLogout={handleLogout}>
                    {!isMobile && <Link to="/my-reviews" className="rn-cab-btn">Мої відгуки</Link>}
                </CabinetSidebar>
            )}
        >
            {isMobile && view === 'profile' && (
                /* ---------- телефон, «Профіль»: одразу «Мої відгуки» ---------- */
                <section className="rn-cab-myrev">
                    <h2 className="rn-cab-myrev__title">Мої відгуки</h2>
                    <MyReviewsList />
                </section>
            )}
            {isMobile && view === 'trips' && (
                /* ---------- телефон: вкладки «Заброньоване / Історія / Список бажань» ---------- */
                <section className="rn-cab-tabs">
                    <img className="rn-cab-tabs__mark" src={logoMark} alt="" aria-hidden="true" />
                    <h2 className="rn-cab-tabs__title">{TABS.find((t) => t.id === tab).label}</h2>
                    <div className="rn-cab-tabs__bar" role="tablist">
                        {TABS.map((t) => (
                            <button
                                key={t.id}
                                type="button"
                                role="tab"
                                aria-selected={tab === t.id}
                                aria-label={t.label}
                                className={`rn-cab-tabs__tab ${tab === t.id ? 'is-active' : ''}`}
                                onClick={() => setTab(t.id)}
                            >
                                <Icon name={t.icon} size="34" />
                            </button>
                        ))}
                    </div>
                    <div className="rn-cab-tabs__panel" role="tabpanel">
                        {tab === 'booked' && (active.length ? active.map((b) => bookingRow(b, false)) : <p className="rn-cab-empty">У вас немає активних бронювань.</p>)}
                        {tab === 'history' && (history.length ? history.map((b) => bookingRow(b, true)) : <p className="rn-cab-empty">Історія бронювань порожня.</p>)}
                        {tab === 'wish' && (favorites.length
                            ? favorites.map((f) => <div className="rn-cab-wish" key={f.id}><PropertyListItem property={f.property} /></div>)
                            : <p className="rn-cab-empty">Додавайте житло в обране сердечком - воно зʼявиться тут.</p>)}
                    </div>
                </section>
            )}
            {!isMobile && (
                <>
                <CabinetSection title="Чат">
                    <ChatPreview text="Тут зʼявляться повідомлення від власників житла, яке ви забронювали." />
                </CabinetSection>

                <CabinetSection
                    title="Заброньоване житло"
                    items={active}
                    visible={1}
                    renderItem={(b) => bookingRow(b, false)}
                    empty="У вас немає активних бронювань."
                />

                <CabinetSection
                    title="Історія"
                    items={history}
                    visible={2}
                    renderItem={(b) => bookingRow(b, true)}
                    empty="Історія бронювань порожня."
                />

                <CabinetSection
                    title="Список бажань"
                    items={favorites}
                    visible={1}
                    renderItem={(f) => (
                        <div className="rn-cab-wish" key={f.id}>
                            <PropertyListItem property={f.property} />
                        </div>
                    )}
                    empty="Додавайте житло в обране сердечком - воно зʼявиться тут."
                />
                </>
            )}
        </CabinetLayout>
    );
};

export default Profile;