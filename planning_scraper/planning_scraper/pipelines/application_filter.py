"""
Application Filter Pipeline - filters to residential/householder applications only.

This pipeline runs after approval filter (priority 50) to avoid processing
non-residential applications.

Uses the ApplicationStateTracker to coordinate with async pipelines.
"""

import logging
from scrapy.exceptions import DropItem

from ..items.application import PlanningApplicationItem
from ..services.application_filter import ResidentialApplicationFilter
from ..utils.state_tracker import ApplicationStateTracker


class ApplicationFilterPipeline:
    """
    Filter pipeline that keeps only residential/householder applications.

    Target application types:
    - Extensions and alterations
    - Refurbishments
    - Loft conversions
    - Small new builds (up to 10 houses or 20 apartments)

    Non-matching applications are dropped before any PDF downloads occur.
    """

    def __init__(self):
        self.filter = ResidentialApplicationFilter()
        self.logger = logging.getLogger(__name__)
        self.stats = {
            "total_applications": 0,
            "accepted": 0,
            "rejected": 0,
        }

    @classmethod
    def from_crawler(cls, crawler):
        """Create pipeline instance from crawler."""
        return cls()

    def open_spider(self, spider):
        """Initialize state tracker on spider if not already present."""
        # Initialize the rejected applications set (legacy)
        if not hasattr(spider, "_rejected_applications"):
            spider._rejected_applications = set()

        # Initialize the application state tracker (shared across pipelines)
        if not hasattr(spider, "_app_state"):
            spider._app_state = ApplicationStateTracker()

    def process_item(self, item, spider):
        """
        Process an item through the residential filter.

        Only PlanningApplicationItems are filtered - DocumentItems pass through.
        """
        # Only filter PlanningApplicationItems
        if not isinstance(item, PlanningApplicationItem):
            return item

        if getattr(spider, "skip_application_filters", False):
            return item

        self.stats["total_applications"] += 1

        application_type = item.get("application_type", "")
        proposal = item.get("proposal", "")

        if self.filter.is_residential(application_type, proposal):
            self.stats["accepted"] += 1
            self.logger.debug(
                f"Accepted residential application: {item.get('application_reference')}"
            )
            return item

        # Get rejection reason for logging
        reason = self.filter.get_rejection_reason(application_type, proposal)
        self.stats["rejected"] += 1

        self.logger.debug(
            f"Rejected non-residential application: {item.get('application_reference')} - {reason}"
        )

        # Mark as rejected so document filter can drop its documents
        self._mark_application_rejected(item, spider)
        raise DropItem(
            f"Non-residential application dropped: {item.get('application_reference')}"
        )

    def _mark_application_rejected(self, item, spider):
        """Mark an application as rejected so its documents will be dropped."""
        council = item.get("council_name", "")
        ref = item.get("application_reference", "")
        key = f"{council}:{ref}"

        # Mark in state tracker (primary mechanism)
        if hasattr(spider, "_app_state"):
            spider._app_state.mark_rejected(key)

        # Also mark in legacy set for backwards compatibility
        if not hasattr(spider, "_rejected_applications"):
            spider._rejected_applications = set()
        spider._rejected_applications.add(key)

    def close_spider(self, spider):
        """Log statistics when spider closes."""
        self.logger.info(
            f"Application filter stats: {self.stats['total_applications']} total, "
            f"{self.stats['accepted']} accepted, {self.stats['rejected']} rejected"
        )
        spider.crawler.stats.set_value(
            "application_filter/total", self.stats["total_applications"]
        )
        spider.crawler.stats.set_value(
            "application_filter/accepted", self.stats["accepted"]
        )
        spider.crawler.stats.set_value(
            "application_filter/rejected", self.stats["rejected"]
        )
