import { Outlet } from 'react-router-dom';
import Header from './Header';
import Footer from './Footer';
import MobileNav from './MobileNav';
import '../../styles/mobile.css'; // правила для телефона

const Layout = () => (
    <div className="app-layout">
        <Header />
        <main className="main-content">
            <Outlet />
        </main>
        <Footer />
        <MobileNav />
    </div>
);

export default Layout;