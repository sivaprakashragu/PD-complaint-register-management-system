<<<<<<< HEAD
# PD-COMPLAINT

Police department complaint registration and management system built with **Flask**, **Supabase**, and **ReportLab** (PDF export).

## Project Structure

```
PD-COMPLAINT-management-system-main/
├── app.py
├── requirements.txt
├── schema.sql
├── .env.example
└── templates/
    ├── complaint.html
    ├── edit.html
    ├── login.html
    ├── register.html
    └── view.html
```

## Setup

1. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

2. **Create Supabase tables**
   - Open your Supabase project → **SQL Editor**.
   - Run the SQL in `schema.sql` to create the `users` and `complaints` tables.

3. **Configure environment variables**
   - Copy `.env.example` to `.env`:
     ```
     SUPABASE_URL=https://your-project-ref.supabase.co
     SUPABASE_SECRET_KEY=your-supabase-secret-key
     FLASK_SECRET_KEY=your-random-secret
     ```
   - `app.py` checks `SUPABASE_SECRET_KEY` first (recommended for server-side Flask), then `SUPABASE_KEY`, then `SUPABASE_PUBLISHABLE_KEY`. Make sure you run the `GRANT` statements in `schema.sql` so `service_role` has access to `users` and `complaints`.

4. **Run the app**
   ```bash
   python app.py
   ```
   Open `http://127.0.0.1:5000` in your browser.

5. **Create an Admin account**
   - Register an account via `/register`.
   - In Supabase **SQL Editor**, promote it to admin:
     ```sql
     UPDATE users SET role = 'admin' WHERE username = 'your_username';
     ```
=======
# PD-complaint-register-management-system
>>>>>>> e100bbce9f01b927fafcfed9053aca8a7fff1ec6
