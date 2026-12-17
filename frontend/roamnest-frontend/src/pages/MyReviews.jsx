import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
import { getMyReviews, updateReview, deleteReview } from '../api/reviews';
import { getMyBookings } from '../api/bookings';
import { getPropertyById } from '../api/properties';
import { asList, mainImage } from '../components/cabinet/useCabinetData';
import Icon from '../components/common/Icon';
import placeholder from '../assets/property-placeholder.jpg';
import './MyReviews.css';

const HOURS_48 = 48 * 60 * 60 * 1000;

// редагувати можна 48 годин після публікації (правило бекенду)
const canEdit = (r) => r.published_at && Date.now() - new Date(r.published_at).getTime() < HOURS_48;

const dayMonth = (s) => (s ? s.split('-').reverse().slice(0, 2).join('.') : '');
const year = (s) => (s ? s.slice(0, 4) : '');
const fullDate = (s) => (s ? new Date(s).toLocaleDateString('uk-UA') : '');

const scoreClass = (n) => (n >= 8 ? 'is-good' : n >= 5 ? 'is-mid' : 'is-low');

const ReviewCard = ({ review, booking, place, onSaved, onDeleted }) => {
    const [editing, setEditing] = useState(false);
    const [comment, setComment] = useState(review.comment || '');
    const [rating, setRating] = useState(review.overall_rating);
    const [error, setError] = useState('');
    const editable = canEdit(review);

    const save = async () => {
        setError('');
        try {
            onSaved(await updateReview(review.id, { comment, overall_rating: Number(rating) }));
            setEditing(false);
        } catch (err) {
            setError(err.response?.data?.detail || 'Не вдалося зберегти.');
        }
    };

    const remove = async () => {
        if (!window.confirm('Видалити цей відгук?')) return;
        try {
            await deleteReview(review.id);
            onDeleted(review.id);
        } catch (err) {
            alert(err.response?.data?.detail || 'Не вдалося видалити.');
        }
    };

    return (
        <article className={`rn-review ${editable ? 'rn-review--editable' : ''}`}>
            <div className="rn-review__media">
                <img src={mainImage(place) || placeholder} alt="" />
                {editable && (
                    <button type="button" className="rn-review__trash" onClick={remove} aria-label="Видалити відгук">
                        <Icon name="trash" size="22" />
                    </button>
                )}
            </div>

            <div className="rn-review__body">
                <Link to={`/properties/${booking?.property_id}`} className="rn-review__title">
                    {booking?.property_title || place?.title || 'Житло'}
                </Link>
                <div className="rn-review__row">
                    <span className="rn-review__city">{[place?.city, place?.country].filter(Boolean).join(', ')}</span>
                    {booking && (
                        <span className="rn-review__dates">
                            <span>{dayMonth(booking.check_in)}<small>.{year(booking.check_in)}</small></span>
                            <i />
                            <span>{dayMonth(booking.check_out)}<small>.{year(booking.check_out)}</small></span>
                        </span>
                    )}
                </div>

                <div className="rn-review__line" />

                {editing ? (
                    <>
                        <label className="rn-review__rating-edit">
                            Оцінка
                            <select value={rating} onChange={(e) => setRating(e.target.value)}>
                                {Array.from({ length: 10 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
                            </select>
                            /10
                        </label>
                        <textarea className="rn-review__textarea" value={comment} onChange={(e) => setComment(e.target.value)} rows={6} />
                        {error && <p className="rn-review__error">{error}</p>}
                    </>
                ) : (
                    <>
                        <span className={`rn-review__score ${scoreClass(review.overall_rating)}`}>
                            <b>{review.overall_rating}</b>/10
                        </span>
                        <p className="rn-review__text">{review.comment || 'Без коментаря'}</p>
                    </>
                )}

                <div className="rn-review__footer">
                    {editing ? (
                        <span className="rn-review__actions">
                            <button type="button" onClick={save}>Зберегти</button>
                            <button type="button" className="is-muted" onClick={() => setEditing(false)}>Скасувати</button>
                        </span>
                    ) : editable ? (
                        <button type="button" className="rn-review__edit" onClick={() => setEditing(true)}>
                            Редагувати відгук <Icon name="pencil" size="1em" />
                        </button>
                    ) : review.status === 'PENDING' ? (
                        <span className="rn-review__status">На модерації</span>
                    ) : review.status === 'REJECTED' ? (
                        <span className="rn-review__status is-rejected">Відхилено</span>
                    ) : <span />}
                    <span className="rn-review__date">{fullDate(review.published_at || review.created_at)}</span>
                </div>
            </div>

            {editable && <p className="rn-review__note">Ви можете змінити відгук протягом 48 годин після публікації!</p>}
        </article>
    );
};

// Список моїх відгуків
export const MyReviewsList = () => {
    const { user } = useAuth();
    const [reviews, setReviews] = useState([]);
    const [bookings, setBookings] = useState({});
    const [places, setPlaces] = useState({});
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        if (!user) return;
        const load = async () => {
            try {
                const [r, b] = await Promise.all([getMyReviews(), getMyBookings(user.id)]);
                const bookingList = asList(b);
                setReviews(asList(r));
                setBookings(Object.fromEntries(bookingList.map((x) => [x.id, x])));

                const ids = [...new Set(bookingList.map((x) => x.property_id).filter(Boolean))];
                const loaded = await Promise.all(ids.map((id) => getPropertyById(id).catch(() => null)));
                setPlaces(Object.fromEntries(loaded.filter(Boolean).map((p) => [p.id, p])));
            } catch {
                setReviews([]);
            } finally {
                setLoading(false);
            }
        };
        load();
    }, [user]);

    const onSaved = (updated) => setReviews((list) => list.map((r) => (r.id === updated.id ? { ...r, ...updated } : r)));
    const onDeleted = (id) => setReviews((list) => list.filter((r) => r.id !== id));

    return (
        <>
            {loading && <p className="rn-reviews__empty">Завантаження…</p>}
            {!loading && reviews.length === 0 && (
                <p className="rn-reviews__empty">
                    Ви ще не залишали відгуків. Відгук можна залишити в кабінеті, в «Історії» завершених бронювань.
                </p>
            )}
            <div className="rn-reviews__track">
                {reviews.map((r) => {
                    const booking = bookings[r.booking];
                    return (
                        <ReviewCard
                            key={r.id}
                            review={r}
                            booking={booking}
                            place={places[booking?.property_id]}
                            onSaved={onSaved}
                            onDeleted={onDeleted}
                        />
                    );
                })}
            </div>
        </>
    );
};

const MyReviews = () => {
    const navigate = useNavigate();
    useEffect(() => {
        const nav = document.querySelector('.top-nav');
        if (!nav) return undefined;
        const update = () => document.documentElement.style.setProperty('--rn-nav-h', `${nav.offsetHeight}px`);
        update();
        const ro = new ResizeObserver(update);
        ro.observe(nav);
        return () => ro.disconnect();
    }, []);

    return (
        <div className="rn-reviews">
            <h1 className="rn-reviews__heading">Мої відгуки</h1>

            <div className="rn-reviews__top">
                <button type="button" className="rn-reviews__back" onClick={() => navigate(-1)}>
                    <span aria-hidden="true">↰</span> Назад
                </button>
                <nav className="rn-reviews__crumbs">
                    <Link to="/">Головна</Link>\<Link to="/profile">Кабінет</Link>\<span>Відгуки</span>
                </nav>
            </div>

            <div className="rn-reviews__panel">
                <MyReviewsList />
            </div>
        </div>
    );
};

export default MyReviews;