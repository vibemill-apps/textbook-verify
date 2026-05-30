import os
from flask import Flask, render_template, redirect, url_for, request, flash, abort
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime
from uuid import uuid4

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///marketplace.db')
app.config['UPLOAD_FOLDER'] = 'static/uploads'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# Models
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256))
    reputation = db.Column(db.Float, default=5.0)
    listings = db.relationship('Item', backref='seller', lazy=True)
    reviews_given = db.relationship('Review', foreign_keys='Review.reviewer_id', backref='reviewer', lazy=True)
    reviews_received = db.relationship('Review', foreign_keys='Review.seller_id', backref='seller_review', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Item(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Float, nullable=False)
    category = db.Column(db.String(100))
    isbn = db.Column(db.String(20))
    condition = db.Column(db.String(50))
    image_barcode = db.Column(db.String(200))
    image_spine = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    sold = db.Column(db.Boolean, default=False)
    interest_count = db.Column(db.Integer, default=0)
    flagged = db.Column(db.Boolean, default=False)
    seller_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    rating = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    reviewer_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    seller_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('item.id'), nullable=False)

class Interest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('item.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('user_id', 'item_id'),)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Routes
@app.route('/')
def index():
    category = request.args.get('category')
    query = request.args.get('q')
    items = Item.query.filter_by(sold=False)
    if category:
        items = items.filter_by(category=category)
    if query:
        items = items.filter(Item.title.contains(query) | Item.description.contains(query))
    items = items.order_by(Item.created_at.desc()).all()
    categories = db.session.query(Item.category).distinct().all()
    categories = [c[0] for c in categories if c[0]]
    return render_template('index.html', items=items, categories=categories, selected_category=category, query=query)

@app.route('/items/<int:id>')
def detail(id):
    item = Item.query.get_or_404(id)
    reviews = Review.query.filter_by(seller_id=item.seller_id).all()
    seller_avg = sum(r.rating for r in reviews) / len(reviews) if reviews else 5.0
    already_interested = False
    if current_user.is_authenticated:
        interest = Interest.query.filter_by(user_id=current_user.id, item_id=item.id).first()
        if interest:
            already_interested = True
    return render_template('detail.html', item=item, seller_avg=seller_avg, reviews=reviews, already_interested=already_interested)

@app.route('/post', methods=['GET', 'POST'])
@login_required
def post():
    if request.method == 'POST':
        title = request.form.get('title')
        description = request.form.get('description')
        price = request.form.get('price')
        category = request.form.get('category')
        isbn = request.form.get('isbn')
        condition = request.form.get('condition')
        barcode_file = request.files.get('image_barcode')
        spine_file = request.files.get('image_spine')
        if not all([title, description, price, barcode_file, spine_file]):
            flash('Required fields missing')
            return render_template('post.html')
        if not allowed_file(barcode_file.filename) or not allowed_file(spine_file.filename):
            flash('Invalid file type')
            return render_template('post.html')
        barcode_filename = secure_filename(uuid4().hex + '_' + barcode_file.filename)
        spine_filename = secure_filename(uuid4().hex + '_' + spine_file.filename)
        barcode_file.save(os.path.join(app.config['UPLOAD_FOLDER'], barcode_filename))
        spine_file.save(os.path.join(app.config['UPLOAD_FOLDER'], spine_filename))
        item = Item(
            title=title,
            description=description,
            price=float(price),
            category=category,
            isbn=isbn,
            condition=condition,
            image_barcode=barcode_filename,
            image_spine=spine_filename,
            seller_id=current_user.id
        )
        db.session.add(item)
        db.session.commit()
        flash('Listing posted!')
        return redirect(url_for('detail', id=item.id))
    return render_template('post.html')

@app.route('/items/<int:id>/interest', methods=['POST'])
@login_required
def interest(id):
    item = Item.query.get_or_404(id)
    if item.sold:
        flash('Item already sold')
        return redirect(url_for('detail', id=id))
    existing = Interest.query.filter_by(user_id=current_user.id, item_id=id).first()
    if existing:
        flash('You already expressed interest')
    else:
        interest = Interest(user_id=current_user.id, item_id=id)
        db.session.add(interest)
        item.interest_count += 1
        db.session.commit()
        flash('Interest recorded!')
    return redirect(url_for('detail', id=id))

@app.route('/items/<int:id>/sold', methods=['POST'])
@login_required
def mark_sold(id):
    item = Item.query.get_or_404(id)
    if item.seller_id != current_user.id:
        abort(403)
    item.sold = True
    db.session.commit()
    flash('Marked as sold')
    return redirect(url_for('detail', id=id))

@app.route('/items/<int:id>/flag', methods=['POST'])
@login_required
def flag(id):
    item = Item.query.get_or_404(id)
    item.flagged = True
    db.session.commit()
    flash('Listing flagged for review')
    return redirect(url_for('detail', id=id))

@app.route('/dashboard')
@login_required
def dashboard():
    listings = Item.query.filter_by(seller_id=current_user.id).order_by(Item.created_at.desc()).all()
    reviews = Review.query.filter_by(seller_id=current_user.id).all()
    avg_rating = sum(r.rating for r in reviews) / len(reviews) if reviews else 5.0
    return render_template('dashboard.html', listings=listings, reviews=reviews, avg_rating=avg_rating)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            next_page = request.args.get('next')
            return redirect(next_page or url_for('index'))
        flash('Invalid username or password')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        confirm = request.form.get('confirm')
        if password != confirm:
            flash('Passwords do not match')
            return render_template('register.html')
        if User.query.filter_by(username=username).first():
            flash('Username already taken')
            return render_template('register.html')
        if User.query.filter_by(email=email).first():
            flash('Email already registered')
            return render_template('register.html')
        user = User(username=username, email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        login_user(user)
        return redirect(url_for('index'))
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.route('/review/<int:seller_id>/<int:item_id>', methods=['POST'])
@login_required
def review(seller_id, item_id):
    rating = int(request.form.get('rating', 5))
    comment = request.form.get('comment', '')
    review = Review(rating=rating, comment=comment, reviewer_id=current_user.id, seller_id=seller_id, item_id=item_id)
    db.session.add(review)
    # Update seller reputation
    seller = User.query.get(seller_id)
    all_reviews = Review.query.filter_by(seller_id=seller_id).all()
    avg = sum(r.rating for r in all_reviews) / len(all_reviews)
    seller.reputation = avg
    db.session.commit()
    flash('Review submitted')
    return redirect(url_for('detail', id=item_id))

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)
# trying
