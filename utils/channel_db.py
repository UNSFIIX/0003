"""
Channel-as-Database utilities for Telegram Bot.

This module provides functions to store and retrieve data using Telegram channels
as the primary database. Data is stored as JSON messages in channels.

Architecture:
- CATALOG_CHANNEL: Pinned JSON message contains product catalog
- DATABASE_CHANNEL: Single pinned JSON message contains ALL data (orders, users, stock)
- ADMIN_GROUP: Used for forwarding receipts and order management

Note: Telegram Bot API doesn't provide a way to iterate through channel messages.
Instead, we use a single pinned message that contains all database records.
"""

import json
import logging
from datetime import datetime
from typing import Optional, Dict, List, Any
from aiogram import Bot
from aiogram.enums import ParseMode

logger = logging.getLogger(__name__)


# ==================== CORE CHANNEL OPERATIONS ====================

async def save_json_to_channel(
    bot: Bot,
    channel_id: int,
    data: dict,
    message_id: Optional[int] = None
) -> Optional[int]:
    """
    Save JSON data to a channel. If message_id is provided, edit existing message.
    Otherwise, send a new message and return its ID.
    
    Args:
        bot: Aiogram Bot instance
        channel_id: Target channel ID
        data: Dictionary to save as JSON
        message_id: Optional existing message ID to edit
    
    Returns:
        Message ID of the saved data
    """
    try:
        json_text = json.dumps(data, ensure_ascii=False, indent=2)
        
        # Telegram has a 4096 character limit for messages
        # Split into chunks if needed
        if len(json_text) > 4000:
            # For large data, we'll save in multiple messages
            # But for now, let's try to compress
            json_text = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        
        if message_id:
            # Edit existing message
            await bot.edit_message_text(
                chat_id=channel_id,
                message_id=message_id,
                text=f"<pre>{json_text}</pre>",
                parse_mode=ParseMode.HTML
            )
            return message_id
        else:
            # Send new message
            msg = await bot.send_message(
                chat_id=channel_id,
                text=f"<pre>{json_text}</pre>",
                parse_mode=ParseMode.HTML
            )
            return msg.message_id
    except Exception as e:
        logger.error(f"Failed to save JSON to channel {channel_id}: {e}")
        return None


async def get_pinned_message(
    bot: Bot,
    channel_id: int
) -> Optional[dict]:
    """
    Get JSON data from pinned message in a channel.
    
    Args:
        bot: Aiogram Bot instance
        channel_id: Source channel ID
    
    Returns:
        Parsed JSON dictionary or None
    """
    try:
        chat = await bot.get_chat(channel_id)
        if not chat.pinned_message:
            return None
        
        message_text = chat.pinned_message.text
        if not message_text:
            return None
        
        # Extract JSON from <pre> tags if present
        if "<pre>" in message_text:
            json_text = message_text.split("<pre>")[1].split("</pre>")[0]
        else:
            json_text = message_text
        
        return json.loads(json_text)
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON in pinned message from {channel_id}: {e}")
        return None
    except Exception as e:
        logger.error(f"Failed to get pinned message from {channel_id}: {e}")
        return None


async def save_pinned_message(
    bot: Bot,
    channel_id: int,
    data: dict
) -> bool:
    """
    Save data as pinned message in a channel.
    If a pinned message exists, edit it. Otherwise, send and pin a new one.
    """
    try:
        chat = await bot.get_chat(channel_id)
        pinned_msg_id = chat.pinned_message.message_id if chat.pinned_message else None
        
        msg_id = await save_json_to_channel(bot, channel_id, data, pinned_msg_id)
        
        if msg_id and not pinned_msg_id:
            # Pin the new message
            try:
                await bot.pin_chat_message(channel_id, msg_id, disable_notification=True)
            except Exception as e:
                logger.warning(f"Could not pin message: {e}")
        
        return msg_id is not None
    except Exception as e:
        logger.error(f"Failed to save pinned message to {channel_id}: {e}")
        return False


# ==================== CATALOG OPERATIONS ====================

async def get_catalog(bot: Bot, catalog_channel_id: int) -> Dict[str, Any]:
    """
    Load product catalog from pinned message in CATALOG_CHANNEL.
    
    Expected JSON structure:
    {
        "categories": [
            {
                "id": "cat_1",
                "title": "Category Name",
                "parent_id": null,
                "products": [
                    {
                        "id": "prod_1",
                        "title": "Product Name",
                        "description": "Description",
                        "price": 500000,
                        "auto_deliver": true,
                        "stock_key": "prod_1_stock",
                        "expires_at": "2024-12-31T23:59:59"
                    }
                ]
            }
        ],
        "updated_at": "2024-01-01T00:00:00"
    }
    """
    catalog = await get_pinned_message(bot, catalog_channel_id)
    
    if not catalog:
        # Return empty catalog structure
        return {
            "categories": [],
            "updated_at": datetime.utcnow().isoformat()
        }
    
    return catalog


async def save_catalog(bot: Bot, catalog_channel_id: int, catalog: dict) -> bool:
    """Save updated catalog to channel."""
    catalog["updated_at"] = datetime.utcnow().isoformat()
    return await save_pinned_message(bot, catalog_channel_id, catalog)


def get_category_by_id(catalog: dict, category_id: str) -> Optional[dict]:
    """Find a category by ID in the catalog."""
    for cat in catalog.get("categories", []):
        if cat["id"] == category_id:
            return cat
    return None


def get_root_categories(catalog: dict) -> List[dict]:
    """Get all root categories (parent_id is null)."""
    return [cat for cat in catalog.get("categories", []) if cat.get("parent_id") is None]


def get_subcategories(catalog: dict, parent_id: str) -> List[dict]:
    """Get subcategories for a parent category."""
    return [cat for cat in catalog.get("categories", []) if cat.get("parent_id") == parent_id]


def get_products_by_category(catalog: dict, category_id: str) -> List[dict]:
    """Get all products in a category."""
    category = get_category_by_id(catalog, category_id)
    if not category:
        return []
    return category.get("products", [])


def get_product_by_id(catalog: dict, product_id: str) -> Optional[dict]:
    """Find a product by ID across all categories."""
    for cat in catalog.get("categories", []):
        for prod in cat.get("products", []):
            if prod["id"] == product_id:
                return prod
    return None


def is_product_expired(product: dict) -> bool:
    """Check if a product has expired based on expires_at field."""
    expires_at = product.get("expires_at")
    if not expires_at:
        return False
    
    try:
        expiry = datetime.fromisoformat(expires_at)
        return datetime.utcnow() > expiry
    except:
        return False


# ==================== DATABASE OPERATIONS (Orders, Users, Stock) ====================

# The DATABASE_CHANNEL stores ALL data in a single pinned JSON message
# Structure:
# {
#     "orders": [...],
#     "users": [...],
#     "stock": {
#         "prod_1_stock": ["item1", "item2"],
#         "prod_2_stock": ["item3"]
#     }
# }

async def get_database(bot: Bot, database_channel_id: int) -> Dict[str, Any]:
    """Get the entire database from the database channel."""
    db = await get_pinned_message(bot, database_channel_id)
    
    if not db:
        return {
            "orders": [],
            "users": [],
            "stock": {}
        }
    
    return db


async def save_database(bot: Bot, database_channel_id: int, db: dict) -> bool:
    """Save the entire database to the database channel."""
    return await save_pinned_message(bot, database_channel_id, db)


# ==================== STOCK OPERATIONS ====================

async def get_stock(bot: Bot, database_channel_id: int, stock_key: str) -> List[str]:
    """Get available stock items for a product."""
    db = await get_database(bot, database_channel_id)
    return db.get("stock", {}).get(stock_key, [])


async def save_stock(bot: Bot, database_channel_id: int, stock_key: str, items: List[str]) -> bool:
    """Save stock items for a product."""
    db = await get_database(bot, database_channel_id)
    
    if "stock" not in db:
        db["stock"] = {}
    
    db["stock"][stock_key] = items
    
    return await save_database(bot, database_channel_id, db)


async def consume_stock_item(bot: Bot, database_channel_id: int, stock_key: str) -> Optional[str]:
    """
    Consume (take) one item from stock. Returns the item data or None if out of stock.
    """
    db = await get_database(bot, database_channel_id)
    
    items = db.get("stock", {}).get(stock_key, [])
    
    if not items:
        return None
    
    # Take the first item
    item = items[0]
    remaining = items[1:]
    
    # Update stock
    db["stock"][stock_key] = remaining
    
    # Save database
    await save_database(bot, database_channel_id, db)
    
    return item


async def check_stock_available(bot: Bot, database_channel_id: int, stock_key: str) -> bool:
    """Check if stock is available for a product."""
    items = await get_stock(bot, database_channel_id, stock_key)
    return len(items) > 0


async def get_stock_count(bot: Bot, database_channel_id: int, stock_key: str) -> int:
    """Get the count of available stock items."""
    items = await get_stock(bot, database_channel_id, stock_key)
    return len(items)


# ==================== ORDER OPERATIONS ====================

async def save_order(
    bot: Bot,
    database_channel_id: int,
    user_id: int,
    username: Optional[str],
    product_id: str,
    product_title: str,
    amount: float,
    receipt_file_id: Optional[str] = None
) -> Optional[str]:
    """
    Save a new order to database.
    
    Returns:
        Order ID (string)
    """
    db = await get_database(bot, database_channel_id)
    
    # Generate order ID based on timestamp
    order_id = f"ord_{int(datetime.utcnow().timestamp())}_{user_id}"
    
    order_data = {
        "order_id": order_id,
        "user_id": user_id,
        "username": username,
        "product_id": product_id,
        "product_title": product_title,
        "amount": amount,
        "status": "pending",
        "receipt_file_id": receipt_file_id,
        "created_at": datetime.utcnow().isoformat(),
        "updated_at": datetime.utcnow().isoformat()
    }
    
    if "orders" not in db:
        db["orders"] = []
    
    db["orders"].append(order_data)
    
    success = await save_database(bot, database_channel_id, db)
    
    if success:
        return order_id
    
    return None


async def get_orders(
    bot: Bot,
    database_channel_id: int,
    status_filter: Optional[str] = None,
    user_id: Optional[int] = None
) -> List[dict]:
    """Get orders with optional filters."""
    db = await get_database(bot, database_channel_id)
    
    orders = db.get("orders", [])
    
    if status_filter:
        orders = [o for o in orders if o.get("status") == status_filter]
    
    if user_id:
        orders = [o for o in orders if o.get("user_id") == user_id]
    
    return orders


async def get_order_by_id(bot: Bot, database_channel_id: int, order_id: str) -> Optional[dict]:
    """Get a specific order by ID."""
    db = await get_database(bot, database_channel_id)
    
    for order in db.get("orders", []):
        if order.get("order_id") == order_id:
            return order
    
    return None


async def update_order_status(
    bot: Bot,
    database_channel_id: int,
    order_id: str,
    new_status: str
) -> bool:
    """Update order status."""
    db = await get_database(bot, database_channel_id)
    
    for order in db.get("orders", []):
        if order.get("order_id") == order_id:
            order["status"] = new_status
            order["updated_at"] = datetime.utcnow().isoformat()
            
            return await save_database(bot, database_channel_id, db)
    
    return False


async def get_user_orders(
    bot: Bot,
    database_channel_id: int,
    user_id: int
) -> List[dict]:
    """Get all orders for a specific user."""
    return await get_orders(bot, database_channel_id, user_id=user_id)


# ==================== USER DATA OPERATIONS ====================

async def save_user_data(
    bot: Bot,
    database_channel_id: int,
    telegram_id: int,
    username: Optional[str],
    full_name: Optional[str]
) -> bool:
    """Save or update user data."""
    db = await get_database(bot, database_channel_id)
    
    if "users" not in db:
        db["users"] = []
    
    # Check if user exists
    for user in db["users"]:
        if user.get("telegram_id") == telegram_id:
            user["username"] = username
            user["full_name"] = full_name
            user["updated_at"] = datetime.utcnow().isoformat()
            return await save_database(bot, database_channel_id, db)
    
    # Add new user
    user_data = {
        "telegram_id": telegram_id,
        "username": username,
        "full_name": full_name,
        "created_at": datetime.utcnow().isoformat()
    }
    
    db["users"].append(user_data)
    
    return await save_database(bot, database_channel_id, db)


async def get_user_data(bot: Bot, database_channel_id: int, telegram_id: int) -> Optional[dict]:
    """Get user data by telegram ID."""
    db = await get_database(bot, database_channel_id)
    
    for user in db.get("users", []):
        if user.get("telegram_id") == telegram_id:
            return user
    
    return None
